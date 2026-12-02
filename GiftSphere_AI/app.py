"""Streamlit entry point for the shopping and private business chatbots."""
import logging
import re
from datetime import datetime
from secrets import token_hex
from uuid import uuid4

import streamlit as st

import config
import database
import reports
import tools
from graph import Turn, build_graph, invoke
from invoice import money

LOGGER = logging.getLogger(__name__)
CUSTOMER_WELCOME = (
    "Welcome to GiftSphere AI! I'm your intelligent gift shopping assistant. "
    "Tell me your occasion, budget or preferred gift, and I'll help you find the perfect product."
)
OWNER_WELCOME = (
    "Welcome to your GiftSphere AI Business Assistant. I can help you manage customer orders, "
    "monitor inventory, analyze sales, calculate gross profit and prepare accounting reports."
)
EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
OWNER_ACTIONS = (
    ("Pending Orders", "pending", {}),
    ("Approved Orders", "approved", {}),
    ("Completed Orders", "completed", {}),
    ("Customer Purchase Records", "purchases", {}),
    ("Verify Payments", "payments", {}),
    ("Today's Sales", "sales", {"period": "day"}),
    ("Monthly Revenue", "revenue", {"period": "month"}),
    ("Gross Profit", "profit", {"period": "month"}),
    ("Inventory Status", "inventory", {}),
    ("Low Stock Alerts", "low_stock", {}),
    ("Best-Selling Products", "best_sellers", {"period": "all"}),
    ("View Invoices", "invoices", {}),
    ("Generate Daily Report", "report", {"period": "day"}),
    ("Generate Monthly Report", "report", {"period": "month"}),
    ("Export Accounting Report", "report", {"period": "all"}),
)
CUSTOMER_STYLE = """<style>
.stMainBlockContainer { max-width: 70rem; }
[data-testid="stChatMessage"] { border-radius: 1rem; }
.gift-placeholder {
    display: grid; place-items: center; min-height: 6rem; border-radius: .75rem;
    color: #21544c; background: #e9f4ef; text-align: center; font-size: .8rem;
}
.gift-placeholder span { display: block; font-size: 1.7rem; }
</style>"""

st.set_page_config(page_title=config.APP_NAME, page_icon="🎁", layout="centered",
                   initial_sidebar_state="collapsed")


@st.cache_resource(show_spinner=False)
def initialize_app(mode):
    print(f"GiftSphere AI startup mode: {mode}", flush=True)
    print(f"GiftSphere AI database: {config.DATABASE.resolve()}", flush=True)
    database.initialize_database()
    return build_graph()


def new_conversation():
    st.session_state.thread_id = uuid4().hex
    st.session_state.entries = []
    st.session_state.outcome = {}


def download_controls(entry, index, owner):
    order_id = entry.get("invoice_order")
    report = entry.get("report")
    try:
        if order_id:
            file = (tools.get_owner_invoice(order_id) if owner else
                    tools.get_customer_invoice(st.session_state.session_id, order_id))
            st.download_button("Download PDF invoice", file.read_bytes(), file.name,
                               "application/pdf", key=f"invoice-{index}", on_click="ignore")
        if owner and report:
            st.download_button("Download Excel report", reports.download_report(report), report,
                               EXCEL, key=f"report-{index}", on_click="ignore")
    except Exception as error:
        LOGGER.warning("Download failed (%s)", type(error).__name__)
        st.warning("This file is unavailable. Request it again in chat.")


def run_turn(agent, event, message=None, details=None, arguments=None):
    context = Turn(st.session_state.session_id, st.session_state.thread_id, event, details, arguments)
    if message:
        st.session_state.entries.append({"role": "user", "text": message})
    try:
        with st.spinner("Checking GiftSphere records…"):
            outcome = invoke(agent, context, message)
        st.session_state.outcome = outcome
        st.session_state.entries.append({
            "role": "assistant", "text": outcome.get("card_intro") or outcome["response"],
            "report": outcome.get("report"), "invoice_order": outcome.get("invoice_order"),
            "products": outcome.get("products", []),
            "gift_menu": outcome.get("gift_menu", []),
            "choice_request_id": (outcome.get("pending_selection") or {}).get("request_id")
            if outcome.get("intent") in ("add", "choose") and outcome.get("products") else None,
        })
        if event == "chat" and ("groq_notice" not in st.session_state or outcome.get("notice")
                                or outcome.get("intent") not in ("greet", "budget")):
            st.session_state.groq_notice = outcome.get("notice")
    except database.BusinessError as error:
        st.session_state.entries.append({"role": "assistant", "text": str(error)})
    except Exception as error:
        LOGGER.error("Chat turn failed (%s)", type(error).__name__)
        st.session_state.entries.append({
            "role": "assistant", "text": "I couldn't finish that request. Please try again."
        })
    st.rerun()


def product_image(product_id):
    if re.fullmatch(r"[A-Za-z0-9_-]{1,32}", product_id):
        for extension in (".webp", ".png", ".jpg", ".jpeg"):
            image = config.CATALOGUE.parent / "images" / (product_id + extension)
            if image.is_file():
                return image
    return None


def product_cards(agent, products, key, choice_request_id=None):
    if not products:
        return
    page_size = 6
    if len(products) > page_size:
        pages = (len(products) + page_size - 1) // page_size
        page = st.selectbox("Results page", range(1, pages + 1), key=f"{key}-page")
        products = products[(page - 1) * page_size:page * page_size]
    for offset in range(0, len(products), 3):
        columns = st.columns(3)
        for col, product in zip(columns, products[offset:offset + 3]):
            product_id = product["product_id"]
            name = product["product_name"]
            stock = product["stock_quantity"]
            with col.container(border=True):
                image = product_image(product_id)
                if image:
                    st.image(str(image), width="stretch")
                else:
                    st.html('<div class="gift-placeholder"><div><span aria-hidden="true">&#127873;</span>Image placeholder</div></div>')
                st.text(name)
                st.caption(product["description"])
                st.text(f"{money(product['selling_price_paise'])} before tax")
                st.text(f"{money(tools.tax_inclusive_price(product))} incl. tax")
                st.caption(f"{stock} in stock" if stock else "Out of stock")
                quantity = product.get("quantity", 1)
                if quantity > 1:
                    st.caption(f"{money(product['recommendation_total'])} for {quantity}, incl. tax")
                if st.button("Add to Order", key=f"{key}-{product_id}", width="stretch",
                             disabled=stock == 0, help=f"Add {name} to your order"):
                    if choice_request_id:
                        run_turn(agent, "choose", f"Choose {name}", arguments={
                            "product_id": product_id, "request_id": choice_request_id,
                        })
                    else:
                        run_turn(agent, "add", f"Add {quantity} × {name}", arguments={
                            "items": [{"product": product_id, "quantity": quantity}],
                        })


def gift_shortcuts(agent, menu, key):
    for offset in range(0, len(menu), 4):
        for col, option in zip(st.columns(4), menu[offset:offset + 4]):
            label = option["label"]
            if col.button(label, key=f"{key}-{label}", width="stretch"):
                run_turn(agent, option["intent"], label, arguments=option["arguments"])


def shopping_menu(agent):
    if not st.session_state.entries:
        st.subheader("Quick shopping options")
        gift_shortcuts(agent, tools.get_gift_menu(), "shop")

    with st.expander("Gift categories", expanded=not st.session_state.entries):
        categories = tools.get_product_categories()
        if categories:
            selected, action = st.columns([3, 1], vertical_alignment="bottom")
            category = selected.selectbox("Gift category", categories)
            if action.button("Browse category", width="stretch"):
                run_turn(agent, "search", f"Show {category}", arguments={"category": category})
        else:
            st.caption("No gift categories currently have stock.")

    with st.expander("Featured gifts", expanded=not st.session_state.entries):
        featured = tools.get_featured_products()
        if featured:
            product_cards(agent, featured[:3], "featured")
        else:
            st.caption("Featured gifts will appear here when available.")


def confirmation_controls(agent):
    outcome = st.session_state.outcome
    proposal = outcome.get("proposal")
    if proposal:
        with st.container(border=True):
            st.text(proposal["label"])
            confirm, dismiss = st.columns(2)
            if confirm.button("Confirm action", type="primary", key=f"confirm-{proposal['request_id']}"):
                run_turn(agent, "apply")
            if dismiss.button("Dismiss", key=f"dismiss-{proposal['request_id']}"):
                run_turn(agent, "dismiss")


def checkout_controls(agent):
    outcome = st.session_state.outcome
    if outcome.get("checkout"):
        with st.form(f"delivery-{outcome['checkout_quote']['request_id']}"):
            st.markdown("**Delivery details**")
            st.caption("Your details are saved with the order when you confirm.")
            name = st.text_input("Name", max_chars=100)
            phone = st.text_input("Phone number", max_chars=25)
            address = st.text_area("Delivery address", max_chars=500)
            if st.form_submit_button("Confirm order", type="primary"):
                run_turn(agent, "place_order", details={
                    "customer_name": name, "phone_number": phone, "delivery_address": address,
                })
    elif outcome.get("order_items") and st.button("Review order and delivery details", type="primary"):
        run_turn(agent, "checkout")


def conversation_header(owner, welcome):
    left, right = st.columns([3, 2], vertical_alignment="center")
    issue = config.groq_configuration_issue() or st.session_state.get("groq_notice")
    if issue:
        left.caption(f"Local shopping tools available. {issue}" if not owner else issue)
    right.button("New conversation", on_click=new_conversation, width="stretch")
    with st.chat_message("assistant"):
        st.write(welcome)


def conversation_history(agent, owner):
    for index, entry in enumerate(st.session_state.entries):
        with st.chat_message(entry["role"]):
            st.text(entry["text"])
            if not owner:
                gift_shortcuts(agent, entry.get("gift_menu", []), f"chat-menu-{index}")
                product_cards(agent, entry.get("products", []), f"chat-{index}", entry.get("choice_request_id"))
            download_controls(entry, index, owner)


def conversation_input(agent, placeholder):
    prompt = st.chat_input(placeholder, max_chars=2000)
    if prompt:
        run_turn(agent, "chat", prompt)


def refresh_customer_orders():
    orders = tools.get_customer_orders(st.session_state.session_id)
    seen = st.session_state.setdefault("seen_order_states", {})
    notifications = st.session_state.setdefault("order_notifications", [])
    new_messages = tools.order_status_notifications(orders, seen)
    notifications.extend(new_messages)
    del notifications[:-8]
    st.session_state.status_orders = orders
    return orders


def is_active_order(order):
    return order["order_status"] in ("pending", "approved")


def customer_order_status():
    try:
        orders = refresh_customer_orders()
    except Exception as error:
        LOGGER.warning("Order status refresh failed (%s)", type(error).__name__)
        st.warning("Orders are temporarily unavailable. You can still use the shopping chat.")
        orders = st.session_state.get("status_orders", [])
    poll = any(map(is_active_order, orders))
    st.fragment(render_order_status, run_every=4 if poll else None)(poll)


def render_order_status(poll):
    with st.expander("Your orders", expanded=bool(st.session_state.get("status_orders"))):
        manual_refresh = st.button("Refresh Order Status", key="refresh-order-status")
        orders = st.session_state.get("status_orders", [])
        if manual_refresh or (poll and any(map(is_active_order, orders))):
            try:
                orders = refresh_customer_orders()
            except Exception as error:
                LOGGER.warning("Order status refresh failed (%s)", type(error).__name__)
                st.warning("Couldn’t refresh orders. Showing the most recent status.")
        for notification in st.session_state.get("order_notifications", []):
            st.info(notification)
        if not orders:
            st.caption("Confirmed orders for this shopping session will appear here.")
        if any(map(is_active_order, orders)):
            st.caption("Active orders refresh every 4 seconds.")
        prepared = st.session_state.setdefault("order_status_pdfs", {})
        for order in orders:
            order_id = order["order_id"]
            with st.container(border=True):
                st.text(f"ORD-{order_id:06d} · {money(order['total_amount_paise'])}")
                st.text(", ".join(f"{item['quantity']} × {item['product_name']}" for item in order["items"]))
                st.text(f"Order status: {order['order_status'].title()} · Payment: {order['payment_status'].title()}")
                updated = datetime.fromisoformat(order["updated_at"]).strftime("%d %b %Y, %H:%M:%S IST")
                st.caption(f"Last updated {updated}")
                if not order["invoice_available"]:
                    st.caption("Invoice available after the sale is completed.")
                    continue
                st.caption("Invoice available")
                if order_id not in prepared and st.button("Prepare PDF invoice", key=f"prepare-invoice-{order_id}"):
                    try:
                        path = tools.get_customer_invoice(st.session_state.session_id, order_id)
                        prepared[order_id] = (path.name, path.read_bytes())
                    except Exception as error:
                        LOGGER.warning("Invoice preparation failed (%s)", type(error).__name__)
                        st.warning("Couldn’t prepare the invoice. Try again.")
                if order_id in prepared:
                    filename, pdf = prepared[order_id]
                    st.download_button("Download PDF invoice", pdf, filename, "application/pdf",
                                       key=f"status-invoice-{order_id}", on_click="ignore")


def render_customer_interface(agent):
    st.title("GiftSphere AI – Gift Shopping Assistant")
    st.caption(config.BUSINESS_NAME)
    conversation_header(False, CUSTOMER_WELCOME)
    st.html(CUSTOMER_STYLE)
    shopping_menu(agent)
    conversation_history(agent, owner=False)
    confirmation_controls(agent)
    checkout_controls(agent)
    customer_order_status()
    conversation_input(agent, "Ask about gifts or your order")


def render_owner_interface(agent):
    st.title("GiftSphere AI – Private Business Assistant")
    conversation_header(True, OWNER_WELCOME)
    try:
        summary = tools.get_business_summary()
    except Exception as error:
        LOGGER.error("Business summary failed (%s)", type(error).__name__)
        st.warning("The business summary is unavailable. Try refreshing.")
    else:
        st.subheader("Business summary")
        for column, (label, field) in zip(st.columns(3), (
            ("Today's revenue", "revenue"), ("Today's gross profit", "gross_profit"),
            ("Tax collected today", "tax"),
        )):
            column.metric(label, money(summary[field]))
        for column, (label, field) in zip(st.columns(3), (
            ("Pending orders", "pending_orders"), ("Completed orders", "completed_orders"),
            ("Low-stock products", "low_stock"),
        )):
            column.metric(label, summary[field])

    with st.expander("Business quick actions", expanded=True):
        for offset in range(0, len(OWNER_ACTIONS), 4):
            for col, (label, intent, arguments) in zip(st.columns(4), OWNER_ACTIONS[offset:offset + 4]):
                if col.button(label, key=f"owner-{label}", width="stretch"):
                    run_turn(agent, intent, label, arguments=arguments)
    conversation_history(agent, owner=True)
    confirmation_controls(agent)
    conversation_input(agent, "Ask about orders, inventory, sales or accounting...")


def main():
    try:
        config.validate(st.get_option("server.address"))
        agent = initialize_app(config.MODE)
    except Exception as error:
        if isinstance(error, ValueError) and type(error) is ValueError:
            st.error(str(error))
        else:
            LOGGER.error("Startup failed (%s)", type(error).__name__)
            st.error("GiftSphere could not initialize SQLite or load the demonstration catalogue.")
        st.stop()
    if "session_id" not in st.session_state:
        st.session_state.session_id = token_hex(32)
    if "thread_id" not in st.session_state:
        new_conversation()

    if config.MODE == "owner":
        render_owner_interface(agent)
    else:
        render_customer_interface(agent)


if __name__ == "__main__":
    main()
