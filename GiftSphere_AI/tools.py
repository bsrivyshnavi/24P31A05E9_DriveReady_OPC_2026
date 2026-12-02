"""Structured, mode-specific tool contracts and executable business operations."""
import re
from uuid import uuid4

from pydantic import Field

import accounting
import config
import database
import reports
from database import BusinessError
from invoice import calculate_invoice, invoice_pdf, money
from models import CustomerDetails, OrderID, Paise, PaymentMethod, Period, Quantity, StrictInput


class Search(StrictInput):
    query: str = Field(default="", max_length=160)


class CatalogueSearch(Search):
    category: str | None = Field(default=None, max_length=100)


class Recommendation(Search):
    occasion: str | None = Field(default=None, max_length=80)
    recipient: str | None = Field(default=None, max_length=80)
    budget_paise: Paise | None = None
    quantity: Quantity | None = None
    alternatives: bool = False


class Selection(StrictInput):
    product: str = Field(default="", max_length=160)
    quantity: Quantity = 1


class Selections(StrictInput):
    items: list[Selection] = Field(min_length=1, max_length=100)


class Removal(Selection):
    quantity: Quantity | None = None


class Removals(StrictInput):
    items: list[Removal] = Field(min_length=1, max_length=100)


class OrderReference(StrictInput):
    order_id: OrderID | None = None


class Verification(OrderReference):
    method: PaymentMethod | None = None


class StockAdjustment(StrictInput):
    product: str = Field(min_length=1, max_length=160)
    change: int = Field(strict=True, ge=-1000000, le=1000000)


class DateRange(StrictInput):
    period: Period = "month"
    start: str | None = Field(default=None, max_length=10)
    end: str | None = Field(default=None, max_length=10)


class OrderHistoryRange(DateRange):
    period: Period = "all"


CUSTOMER_TOOLS = {
    "recommend": (Recommendation, "Recommend gifts. Put relationships such as mother or teacher in recipient. Budget is total in integer paise including tax. Query contains a product preference or category only."),
    "catalogue": (StrictInput, "List the full customer catalogue when asked to browse all gifts."),
    "menu": (StrictInput, "Show in-stock gift categories and shopping shortcuts."),
    "search": (CatalogueSearch, "Find gifts by a product name, category, or description. Use category only when the exact category name is known."),
    "details": (Selection, "Get the selling price and public details of one named product."),
    "stock": (Selection, "Check a product's current availability for a quantity."),
    "add": (Selections, "Add one or more actual products by name or ID and positive quantity to the draft."),
    "set": (Selections, "Set positive quantities for products already selected. An empty product refers to the current selection."),
    "remove": (Removals, "Remove the requested quantity of a named draft item. Omit quantity to remove the entire item."),
    "clear": (StrictInput, "Clear the draft before checkout."),
    "bill": (StrictInput, "Show the current order summary and calculate the exact total."),
    "checkout": (StrictInput, "Show the cart summary and ask the customer to supply delivery details locally. Cannot confirm an order."),
    "orders": (OrderReference, "Show order status for this shopping session."),
    "invoice": (OrderReference, "Retrieve this session's final invoice for a completed order."),
    "cancel": (OrderReference, "Propose cancelling a pending order in this session."),
}
OWNER_TOOLS = {
    "pending": (OrderHistoryRange, "List pending orders."),
    "approved": (OrderHistoryRange, "List approved orders."),
    "completed": (OrderHistoryRange, "List completed orders."),
    "purchases": (OrderHistoryRange, "List completed customer purchase records and associated invoices."),
    "payments": (StrictInput, "Find approved orders with payments awaiting simulated verification."),
    "approve": (OrderReference, "Propose approval for an order. Human confirmation required."),
    "reject": (OrderReference, "Propose rejection for an order. Human confirmation required."),
    "verify": (Verification, "Propose simulated payment verification. Ask for a method if omitted."),
    "complete": (OrderReference, "Propose sale completion for an approved order with verified payment."),
    "sales": (DateRange, "Calculate sales summary for the requested period."),
    "financial": (DateRange, "Get units sold, tax, costs, verified collections and payment breakdown for a period."),
    "revenue": (DateRange, "Calculate taxable sales revenue for the requested period."),
    "profit": (DateRange, "Calculate gross profit for the requested period."),
    "inventory": (Search, "Show inventory, optionally filtered by product text."),
    "adjust": (StockAdjustment, "Propose a stock adjustment by signed units. Human confirmation required."),
    "low_stock": (StrictInput, "Show active products at or below the low stock threshold."),
    "best_sellers": (DateRange, "Rank completed sales by quantity in the requested period."),
    "report": (DateRange, "Generate the Excel accounting workbook for the requested period."),
    "invoices": (OrderReference, "List completed invoices or retrieve one invoice by order ID."),
}


def contracts():
    return OWNER_TOOLS if config.MODE == "owner" else CUSTOMER_TOOLS


def search_text(value):
    words = re.findall(r"[a-z0-9]+", value.lower())
    return [word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss")
            else word for word in words]


def matches(query, text):
    return set(search_text(query)).issubset(search_text(text))


def searchable(product):
    return " ".join(product[field] for field in
                    ("product_id", "product_name", "category", "description", "occasion"))


def search_products(query="", private=False):
    if private:
        config.require_owner()
    return [product for product in database.catalogue(private=private) if matches(query, searchable(product))]


def get_all_products(category=None):
    return database.catalogue(available=True, category=category)


def get_product_categories():
    return sorted({product["category"] for product in get_all_products()}, key=str.casefold)


def get_gift_menu():
    products = get_all_products()
    occasions = {value.casefold() for product in products for value in product["occasion"].split("|")}
    recipients = {value.casefold() for product in products for value in product["recipients"].split("|")}
    options = [{"label": f"{occasion.title()} Gifts", "intent": "recommend",
                "arguments": {"occasion": occasion}}
               for occasion in ("birthday", "anniversary", "wedding") if occasion in occasions]
    if any(matches("personalized", searchable(product)) for product in products):
        options.append({"label": "Personalized Gifts", "intent": "search", "arguments": {"query": "personalized"}})
    options.extend({"label": label, "intent": "recommend", "arguments": {"recipient": recipient}}
                   for recipient, label in (("mother", "Gifts for Mother"), ("father", "Gifts for Father"),
                                             ("friend", "Gifts for Friends")) if recipient in recipients)
    if "corporate" in occasions:
        options.append({"label": "Corporate Gifts", "intent": "recommend", "arguments": {"occasion": "corporate"}})
    if any(product["category"].casefold() == "home decor" for product in products):
        options.append({"label": "Home Decor Gifts", "intent": "search", "arguments": {"category": "Home Decor"}})
    if any(tax_inclusive_price(product) <= 50_000 for product in products):
        options.append({"label": "Budget-Friendly Gifts", "intent": "recommend", "arguments": {"budget_paise": 50_000}})
    options.extend({"label": label, "intent": intent, "arguments": {}}
                   for label, intent in (("Browse All Gifts", "catalogue"), ("Shop by Budget", "budget"),
                                         ("Track My Order", "orders")))
    return options


def get_featured_products():
    return database.catalogue(available=True, featured=True)


def tax_inclusive_price(product, quantity=1):
    return calculate_invoice([{**product, "quantity": quantity}])["total_amount_paise"]


def recommend_gifts(query="", occasion=None, budget_paise=None, quantity=1, recipient=None, limit=6, exclude=()):
    products = get_all_products()
    products = [
        product for product in products
        if product["product_id"] not in exclude and product["stock_quantity"] >= quantity
        and matches(query, searchable(product))
        and (not occasion or any(matches(occasion, tag) for tag in product["occasion"].split("|")))
        and (not recipient or recipient.casefold() in product["recipients"].casefold().split("|"))
    ]
    candidates = []
    for product in products:
        total = tax_inclusive_price(product, quantity)
        if budget_paise is None or budget_paise >= total:
            candidates.append({**product, "quantity": quantity, "recommendation_total": total})
    return sorted(candidates, key=lambda product: product["recommendation_total"])[:limit]


def get_products_by_budget(budget_paise, **filters):
    return recommend_gifts(budget_paise=budget_paise, **filters)


def get_products_by_occasion(occasion, **filters):
    return recommend_gifts(occasion=occasion, **filters)


def product_choices(product, private=False):
    candidates = search_products(product, private)
    exact = [candidate for candidate in candidates
             if product.casefold() in (candidate["product_id"].casefold(), candidate["product_name"].casefold())
             or search_text(product) == search_text(candidate["product_name"])]
    return exact or candidates


def get_product_details(product, private=False):
    candidates = product_choices(product, private)
    if len(candidates) == 1:
        return candidates[0]
    if candidates:
        names = ", ".join(f"{row['product_name']} ({row['product_id']})" for row in candidates[:6])
        raise BusinessError(f"Which product did you mean? {names}.")
    alternatives = recommend_gifts()
    names = ", ".join(row["product_name"] for row in alternatives[:3])
    suffix = f" Available alternatives include {names}." if names else ""
    raise BusinessError(f"I couldn't find that product.{suffix}")


def check_stock(product, quantity):
    row = get_product_details(product)
    return {**row, "requested_quantity": quantity, "available": row["stock_quantity"] >= quantity}


def calculate_bill(cart):
    return calculate_order_total(cart)


def calculate_order_total(cart):
    with database.connection() as db:
        return database.quote(db, cart)


def new_checkout(summary):
    return {"request_id": uuid4().hex, "signature": database.quote_signature(summary)}


def customer_session(session_id):
    if config.MODE != "customer" or not isinstance(session_id, str) or not re.fullmatch(r"[a-f0-9]{64}", session_id):
        raise PermissionError("This operation requires a valid shopping session.")
    return session_id


def create_pending_order(session_id, cart, details, checkout, *, confirmed=False):
    session_id = customer_session(session_id)
    if not checkout or confirmed is not True:
        raise BusinessError("Review and confirm the order before placing it.")
    order_id = database.create_order(session_id, cart, CustomerDetails.model_validate(details),
                                     checkout["request_id"], checkout["signature"])
    from graph import start_order_workflow
    try:
        start_order_workflow(order_id, session_id)
    except Exception as error:
        # Checkout already committed. The owner can recover the missing checkpoint.
        import logging
        logging.getLogger(__name__).warning("Approval checkpoint unavailable for order %s (%s)",
                                           order_id, type(error).__name__)
    return order_id


def get_order_status(session_id, order_id=None):
    return get_customer_orders(session_id, order_id)


def get_customer_orders(session_id, order_id=None):
    return database.list_orders(session_id=customer_session(session_id), order_id=order_id)


def order_status_notifications(orders, seen):
    messages = []
    for order in orders:
        order_id = order["order_id"]
        reference = f"ORD-{order_id:06d}"
        previous_id, previous_status, previous_payment = seen.get(order_id, (0, "pending", "unpaid"))
        for event in order["history"]:
            if event["history_id"] <= previous_id:
                continue
            status, payment = event["order_status"], event["payment_status"]
            if payment == "verified" and payment != previous_payment:
                messages.append(f"Payment for order {reference} has been verified.")
            if status != previous_status:
                notice = {
                    "approved": f"Good news! Your order {reference} has been approved by the store owner.",
                    "rejected": f"The store owner declined order {reference}. You can keep shopping here.",
                    "cancelled": f"Order {reference} was cancelled.",
                    "completed": f"Your purchase {reference} is complete. Your invoice is ready to download.",
                }.get(status)
                if notice:
                    messages.append(notice)
            previous_id, previous_status, previous_payment = event["history_id"], status, payment
        seen[order_id] = (previous_id, previous_status, previous_payment)
    return messages


def get_customer_invoice(session_id, order_id):
    return invoice_pdf(*database.invoice_data(order_id, customer_session(session_id)))


def get_owner_invoice(order_id):
    config.require_owner()
    return invoice_pdf(*database.invoice_data(order_id))


def get_orders_by_status(status, period="all", start=None, end=None):
    config.require_owner()
    first, last = accounting.period_range(period, start, end)
    return database.list_orders(status=status, start=first, end=last)


def get_pending_orders(period="all", start=None, end=None):
    return get_orders_by_status("pending", period, start, end)


def get_approved_orders(period="all", start=None, end=None):
    return get_orders_by_status("approved", period, start, end)


def get_completed_orders(period="all", start=None, end=None):
    return get_orders_by_status("completed", period, start, end)


def get_customer_purchase_records(period="all", start=None, end=None):
    config.require_owner()
    first, last = accounting.period_range(period, start, end)
    return accounting.get_sales_by_date_range(first, last)


def get_payments_for_verification():
    return [order for order in get_approved_orders() if order["payment_status"] == "unpaid"]


def get_inventory_status(query=""):
    return search_products(query, private=True)


def get_all_invoices():
    return database.get_invoice_records()


def get_best_selling_products(**period):
    return accounting.get_product_wise_sales(**period)


def get_business_summary():
    config.require_owner()
    today = config.now().date().isoformat()
    with database.connection() as db:
        row = db.execute("""
            SELECT COALESCE(SUM(taxable_sales_paise), 0) AS revenue,
                   COALESCE(SUM(gross_profit_paise), 0) AS gross_profit,
                   COALESCE(SUM(tax_amount_paise), 0) AS tax,
                   (SELECT COUNT(*) FROM orders WHERE order_status = 'pending') AS pending_orders,
                   (SELECT COUNT(*) FROM orders WHERE order_status = 'completed') AS completed_orders,
                   (SELECT COUNT(*) FROM products WHERE active = 1 AND stock_quantity <= ?) AS low_stock
            FROM sales_records WHERE sale_date BETWEEN ? AND ?
        """, (int(config.LOW_STOCK_THRESHOLD), *accounting.sales_bounds(today, today))).fetchone()
        return dict(row)


def get_low_stock_products():
    config.require_owner()
    return [product for product in database.catalogue(private=True)
            if product["active"] and product["stock_quantity"] <= int(config.LOW_STOCK_THRESHOLD)]


def propose_order(action, order_id, method=None, session_id=None):
    if action == "cancel":
        session_id = customer_session(session_id)
    else:
        config.require_owner()
    with database.connection() as db:
        order = database.get_order(db, order_id, session_id if action == "cancel" else None)
    status, paid = order["order_status"], order["payment_status"]
    states = {"approve": ("pending",), "reject": ("pending",), "verify": ("approved",),
              "complete": ("approved",), "cancel": ("pending",)}
    payment = "verified" if action == "complete" else "unpaid"
    if status not in states[action] or paid != payment:
        raise BusinessError(f"Order #{order_id} is {status} with {paid} payment. This action is unavailable.")
    label = f"{action.capitalize()} order #{order_id}"
    if action == "verify":
        label = f"Verify simulated {method} payment for order #{order_id}"
    return {"action": action, "order_id": order_id, "method": method, "request_id": uuid4().hex,
            "label": f"{label} ({money(order['total_amount_paise'])})"}


def propose_adjustment(product, change):
    config.require_owner()
    row = get_product_details(product, private=True)
    current = row["stock_quantity"]
    if not change or not 0 <= current + change <= 1000000:
        raise BusinessError("Enter a nonzero adjustment that leaves valid stock.")
    return {"action": "adjust", "product_id": row["product_id"], "change": change,
            "expected_quantity": current, "request_id": uuid4().hex,
            "label": f"Update {row['product_name']} stock from {current} to {current + change}"}


def apply_proposal(proposal, session_id, *, confirmed=False):
    if not proposal or confirmed is not True:
        raise BusinessError("Review and explicitly confirm the proposed action.")
    action = proposal["action"]
    if action == "cancel":
        database.transition(proposal["order_id"], "cancelled", customer_session(session_id))
        return None
    config.require_owner()
    if action == "adjust":
        database.update_inventory(proposal["product_id"], proposal["change"],
                                  proposal["expected_quantity"], proposal["request_id"])
        return None
    from graph import run_order_action
    return run_order_action(proposal["order_id"], action, proposal.get("method"))
