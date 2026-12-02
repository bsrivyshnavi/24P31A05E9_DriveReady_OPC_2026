"""Supervisor graph with separate conversation and durable order threads."""
import logging
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt
from pydantic import ValidationError

import accounting
import agents
import config
import database
import reports
import tools
from database import BusinessError
from invoice import money
from models import AgentState

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Turn:
    session_id: str
    thread_id: str
    event: str = "chat"
    delivery_details: dict | None = None
    action_arguments: dict | None = None
    workflow_order_id: int | None = None


def classify_node(state: AgentState, runtime: Runtime[Turn]):
    context = runtime.context
    reset = {"response": "", "error": "", "notice": "", "report": None, "invoice_order": None,
             "products": [], "card_intro": None, "gift_menu": [],
             "session_id": context.session_id, "thread_id": context.thread_id,
             "conversation_id": context.thread_id, "trusted_mode": config.MODE}
    if context.event != "chat":
        if context.event not in ("apply", "dismiss"):
            reset["proposal"] = None
        return {**reset, "intent": context.event, "arguments": context.action_arguments or {}}
    text = state["messages"][-1].content.strip().lower().rstrip(".!")
    if state.get("proposal") and text in ("confirm action", "confirm"):
        return {**reset, "intent": "apply", "arguments": {}}
    pending = state.get("pending_selection")
    if pending:
        for product in pending["products"]:
            if text in (product["product_id"].lower(), product["product_name"].lower()):
                return {**reset, "intent": "choose", "arguments": {
                    "product_id": product["product_id"], "request_id": pending["request_id"],
                }}
    intent, args, notice = agents.classify(state["messages"], state.get("customer_requirements", {}),
                                            state.get("order_items", {}))
    return {**reset, "intent": intent, "arguments": args, "notice": notice, "proposal": None}


def format_products(products, *, private=False):
    lines = []
    for product in products:
        price = money(product["selling_price_paise"])
        description = f"{product['product_name']} ({product['product_id']}) — {price} each · {product['stock_quantity']} in stock"
        if private:
            description += f" · cost {money(product['purchase_cost_paise'])}"
            if not product["active"]:
                description += " · inactive"
        if "recommendation_total" in product:
            description += f" · {money(product['recommendation_total'])} for {product['quantity']} incl. tax"
        lines.append(description)
    return "\n".join(lines)


def show_bill(cart):
    summary = tools.calculate_bill(cart)
    lines = [f"{item['quantity']} × {item['product_name']} ({item['product_id']}) at "
             f"{money(item['selling_price_paise'])} — {money(item['subtotal_paise'])}"
             for item in summary["items"]]
    lines.extend(("", f"Subtotal  {money(summary['subtotal_paise'])}",
                  f"Discount  {money(summary['discount_paise'])}",
                  f"Illustrative tax  {money(summary['tax_amount_paise'])}",
                  f"Total  {money(summary['total_amount_paise'])}"))
    return summary, "\n".join(lines)


def bill_state(cart, checkout=False):
    summary, response = show_bill(cart)
    suffix = ("\n\nEnter your delivery details and select Confirm order below."
              if checkout else "\n\nSay “checkout” when you're ready.")
    return {"order_items": cart, "subtotal": summary["subtotal_paise"], "discount": summary["discount_paise"],
            "tax_amount": summary["tax_amount_paise"], "total_amount": summary["total_amount_paise"],
            "checkout": checkout, "proposal": None,
            "checkout_quote": tools.new_checkout(summary) if checkout else None,
            "response": response + suffix}


def recommendation_node(state, args, context):
    requirements = {
        key: value for key, value in state.get("customer_requirements", {}).items()
        if key != "awaiting_budget"
    } if context.event == "chat" else {}
    previous = requirements
    alternatives = args.pop("alternatives", False)
    if args.get("recipient") and args["recipient"] != requirements.get("recipient"):
        requirements = {key: value for key, value in requirements.items() if key not in ("occasion", "query")}
    requirements = {**requirements, **{key: value for key, value in args.items() if value is not None}}
    requirements["quantity"] = requirements.get("quantity") or 1
    filters = dict(requirements)
    history = state.get("recommendation_history", []) if alternatives and requirements == previous else []
    filters["exclude"] = history
    if filters.get("budget_paise") is not None:
        products = tools.get_products_by_budget(**filters)
    elif filters.get("occasion"):
        products = tools.get_products_by_occasion(**filters)
    else:
        products = tools.recommend_gifts(**filters)
    recipient = requirements.get("recipient")
    occasion = requirements.get("occasion")
    intro = "Here are some different in-stock gifts" if alternatives else "Here are some in-stock gifts"
    if recipient:
        intro += f" for your {recipient}"
    if occasion:
        intro += f" for {occasion}"
    if requirements.get("budget_paise") is not None:
        intro += f" within {money(requirements['budget_paise'])}, including tax"
    intro += "."
    if not alternatives and not occasion and requirements.get("budget_paise") is None and not requirements.get("query"):
        intro += " What’s the occasion and your budget? Tell me what they like, too."
    elif not alternatives and requirements.get("budget_paise") is None:
        intro += " What’s your budget?"
    elif not alternatives and not occasion:
        intro += " What’s the occasion?"
    if products:
        response = intro + "\n" + format_products(products)
        if not alternatives and requirements.get("budget_paise") is None:
            requirements["awaiting_budget"] = True
    elif history:
        response = "You’ve seen the gifts that match those filters. Want to change the budget or try another style?"
    else:
        response = "No available products match those filters. Try another budget, occasion or quantity."
    return {"customer_requirements": requirements, "response": response,
            "recommendation_history": [*history, *(product["product_id"] for product in products)],
            "products": products, "card_intro": intro if products else None}


def catalogue_node(state, args, context):
    products = tools.get_all_products()
    if not products:
        return {"response": "There are no gifts in stock right now."}
    intro = f"Browse all {len(products)} in-stock gifts. Select a gift to add it to your order."
    return {"response": intro + "\n" + format_products(products),
            "products": products, "card_intro": intro}


def budget_node(state, args, context):
    return {"customer_requirements": {**state.get("customer_requirements", {}), "awaiting_budget": True},
            "response": "What’s your total budget in rupees? I’ll include tax when finding gifts. For example, say ₹1,000."}


def product_search_node(state, args, context):
    products = (tools.get_all_products(category=args["category"]) if args["category"]
                else tools.search_products(args["query"]))
    if products:
        return {"response": format_products(products), "products": products,
                "card_intro": f"I found {len(products)} matching gifts."}
    suggestions = tools.recommend_gifts(limit=3)
    intro = "I couldn’t find that product. Here are other in-stock gifts." if suggestions else "I couldn’t find that product."
    return {"response": intro + ("\n" + format_products(suggestions) if suggestions else ""),
            "products": suggestions, "card_intro": intro}


def stock_check_node(state, args, context):
    query = args["product"] or state.get("last_product")
    if not query:
        raise BusinessError("Which product would you like to check?")
    if state["intent"] == "stock":
        products = tools.search_products(query)
        if len(products) > 1 and all(
            query.casefold() not in (product["product_name"].casefold(), product["product_id"].casefold())
            for product in products
        ):
            matching = [product for product in products if product["stock_quantity"] >= args["quantity"]]
            return {"response": format_products(matching[:12]) if matching
                    else f"No matching products have {args['quantity']} available."}
        product = tools.check_stock(query, args["quantity"])
    else:
        product = tools.get_product_details(query)
    response = format_products([product])
    if state["intent"] == "details":
        response += f"\n{product['description']}\nIllustrative tax rate: {Decimal(product['tax_rate']):g}%."
    elif not product["available"]:
        alternatives = [row for row in tools.recommend_gifts(quantity=args["quantity"])
                        if row["product_id"] != product["product_id"]]
        response += f"\nThe requested {args['quantity']} units are unavailable."
        if alternatives:
            response += "\n\nIn-stock alternatives\n" + format_products(alternatives[:3])
    return {"last_product": product["product_id"], "response": response}


def order_collection_node(state, args, context):
    intent = state["intent"]
    cart = dict(state.get("order_items", {}))
    if intent == "clear":
        return {"order_items": {}, "last_product": None, "checkout": False, "pending_selection": None,
                "response": "Draft cleared."}
    if intent in ("bill", "checkout"):
        if not cart:
            raise BusinessError("Your draft is empty. Tell me which products and quantities you want.")
        return bill_state(cart, checkout=intent == "checkout")
    last_product = state.get("last_product")
    for index, item in enumerate(args["items"]):
        query = item["product"] or last_product
        if not query:
            raise BusinessError("Tell me which product to change.")
        if intent in ("set", "remove") and query.upper() in cart:
            product_id = query.upper()
        else:
            choices = tools.product_choices(query)
            if intent in ("set", "remove"):
                choices = [product for product in choices if product["product_id"] in cart]
            if intent == "add" and len(choices) > 1:
                in_stock = [product for product in choices
                            if product["stock_quantity"] >= item["quantity"] + cart.get(product["product_id"], 0)]
                if in_stock:
                    request_id = uuid4().hex
                    intro = (f"Which gift did you mean by “{query}”? "
                             f"Choose one below and I’ll add {item['quantity']}.")
                    return {"response": intro + "\n" + format_products(in_stock), "card_intro": intro,
                            "products": in_stock, "pending_selection": {"items": args["items"],
                            "index": index, "request_id": request_id, "products": in_stock}}
                return {"response": f"None of the matching gifts has {item['quantity']} available."}
            if len(choices) == 1:
                product_id = choices[0]["product_id"]
            elif intent in ("set", "remove") and len(choices) > 1:
                raise BusinessError("Which draft item should I change? " +
                                    ", ".join(product["product_name"] for product in choices))
            else:
                product_id = tools.get_product_details(query)["product_id"]
        if intent == "add":
            cart[product_id] = cart.get(product_id, 0) + item["quantity"]
        elif product_id not in cart:
            raise BusinessError("That product isn't in your draft.")
        elif intent == "set":
            cart[product_id] = item["quantity"]
        else:
            quantity = item["quantity"]
            if quantity is None or quantity == cart[product_id]:
                del cart[product_id]
            elif quantity > cart[product_id]:
                raise BusinessError(f"Your draft contains only {cart[product_id]} of that gift.")
            else:
                cart[product_id] -= quantity
        last_product = product_id
    if not cart:
        return {"order_items": {}, "last_product": None, "checkout": False, "checkout_quote": None,
                "pending_selection": None, "response": "Your draft is empty."}
    if last_product not in cart:
        last_product = next(reversed(cart))
    return {**bill_state(cart), "last_product": last_product, "pending_selection": None}


def choose_product_node(state, args, context):
    pending = state.get("pending_selection")
    if not pending or pending["request_id"] != args.get("request_id"):
        raise BusinessError("That choice is no longer open. Use the latest product options or ask again.")
    product_id = args.get("product_id")
    if product_id not in {product["product_id"] for product in pending["products"]}:
        raise BusinessError("Choose one of the products shown.")
    items = [dict(item) for item in pending["items"]]
    items[pending["index"]]["product"] = product_id
    return order_collection_node({**state, "intent": "add"}, {"items": items}, context)


def customer_confirmation_node(state, args, context):
    proposal = state.get("checkout_quote")
    if not state.get("checkout") or not proposal:
        raise BusinessError("Say “checkout” and review the bill before confirming.")
    order_id = tools.create_pending_order(context.session_id, state["order_items"],
                                          context.delivery_details, proposal, confirmed=True)
    workflow_id, _ = database.order_workflow(order_id, context.session_id)
    return {"order_items": {}, "last_product": None, "checkout": False, "checkout_quote": None,
            "pending_selection": None,
            "order_id": order_id, "order_workflow_id": workflow_id,
            "order_status": "pending", "payment_status": "unpaid",
            "response": f"Order #{order_id} (ORD-{order_id:06d}) is pending owner approval. "
                        "You can keep shopping while the order status updates below."}


def format_orders(orders):
    return "\n".join(
        f"Order #{order['order_id']} (ORD-{order['order_id']:06d}) — {order['order_status']} · payment {order['payment_status']} · "
        f"{money(order['total_amount_paise'])} · {order['created_at'][:10]}\n"
        + ", ".join(f"{line['quantity']} × {line['product_name']}" for line in order["items"])
        + ("\n" + " · ".join(order["customer"].values()) if "customer" in order else "")
        for order in orders[:25]
    )


def order_status_node(state, args, context):
    orders = tools.get_order_status(context.session_id, args["order_id"])
    if not orders:
        return {"response": "No matching orders in this shopping session."}
    latest = orders[0]
    return {"response": format_orders(orders), "order_id": latest["order_id"],
            "order_status": latest["order_status"], "payment_status": latest["payment_status"]}


def referenced_order(state, args):
    order_id = args.get("order_id") or state.get("order_id")
    if not order_id:
        raise BusinessError("Include an order number such as “order #1”.")
    return order_id


def invoice_node(state, args, context):
    owner = config.MODE == "owner"
    if owner and args["order_id"] is None:
        invoices = tools.get_all_invoices()
        response = "\n".join(f"{row['invoice_number']} · order #{row['order_id']} · "
                             f"{money(row['total_amount_paise'])}" for row in invoices[:25])
        return {"response": response or "No completed invoices yet. To download one, ask for its order number."}
    order_id = referenced_order(state, args)
    if owner:
        file = tools.get_owner_invoice(order_id)
    else:
        file = tools.get_customer_invoice(context.session_id, order_id)
    return {"invoice_order": order_id, "response": f"Invoice {file.stem} for order #{order_id} is ready."}


def owner_orders_node(state, args, context):
    status = state["intent"]
    lookup = {"pending": tools.get_pending_orders, "approved": tools.get_approved_orders,
              "completed": tools.get_completed_orders}
    orders = lookup[status](**args)
    return {"order_id": orders[0]["order_id"] if len(orders) == 1 else None,
            "response": format_orders(orders) or f"No {status} orders in that period."}


def payment_queue_node(state, args, context):
    orders = tools.get_payments_for_verification()
    if not orders:
        return {"order_id": None, "response": "No approved orders are awaiting payment verification."}
    order_id = orders[0]["order_id"]
    return {"order_id": order_id if len(orders) == 1 else None,
            "response": format_orders(orders) + "\n\n"
            + f"To review a simulated payment, say “Verify payment for order #{order_id} by UPI” "
            "with the actual order number and method."}


def purchase_records_node(state, args, context):
    records = tools.get_customer_purchase_records(**args)
    response = "\n".join(
        f"{row['sale_date'][:10]} · {row['customer']} · order #{row['order_id']} · "
        f"{row['invoice_number']} · {money(row['invoice_total_paise'])}"
        for row in reversed(records[-25:])
    )
    return {"response": response or "No completed customer purchases in that period."}


def proposal_node(state, args, context):
    intent = state["intent"]
    if intent == "adjust":
        proposal = tools.propose_adjustment(**args)
    else:
        order_id = referenced_order(state, args)
        if intent == "verify" and not args.get("method"):
            return {"order_id": order_id, "response": f"Which simulated payment method for order #{order_id}? "
                    "Say “verify payment by UPI”, “Cash”, “Bank transfer”, or “Card” with the verify command."}
        proposal = tools.propose_order(intent, order_id, args.get("method"), context.session_id)
    return {"proposal": proposal, "order_id": proposal.get("order_id", state.get("order_id")),
            "response": proposal["label"] + "\n\nReview the action and select Confirm action, or say “confirm action”."}


def apply_action_node(state, args, context):
    proposal = state.get("proposal")
    order_id = tools.apply_proposal(proposal, context.session_id, confirmed=True)
    result = {"proposal": None, "response": f"Action completed. {proposal['label']}."}
    if order_id is not None:
        result.update(invoice_result(order_id))
        result["response"] += result.pop("invoice_notice")
    return result


def accounting_node(state, args, context):
    if state["intent"] == "best_sellers":
        rows = tools.get_best_selling_products(**args)
        response = "\n".join(f"{row['product_name']} — {row['quantity']} sold" for row in rows[:10])
        return {"response": response or "No completed sales in that period."}
    result = accounting.get_accounting_summary(**args)
    date_label = "All time" if args["period"] == "all" else f"{result['start']} to {result['end']}"
    title = f"{date_label} (IST) · {result['completed_sales']} completed orders"
    fields = {
        "sales": (("Revenue excluding tax", "taxable_sales_paise"), ("Illustrative tax", "tax_amount_paise"),
                  ("Invoice total", "invoice_total_paise"), ("Cost of goods sold", "cost_of_goods_sold_paise"),
                  ("Gross profit", "gross_profit_paise")),
        "revenue": (("Revenue excluding tax", "taxable_sales_paise"),),
        "profit": (("Gross profit", "gross_profit_paise"), ("Cost of goods sold", "cost_of_goods_sold_paise")),
        "financial": (("Revenue excluding tax", "taxable_sales_paise"), ("Cost of goods sold", "cost_of_goods_sold_paise"),
                      ("Gross profit", "gross_profit_paise"), ("Tax collected", "tax_amount_paise"),
                      ("Verified payments collected", "payments_collected_paise"),
                      ("Outstanding payments", "pending_payments_paise")),
    }
    response = "\n".join(f"{label}  {money(result[field])}" for label, field in fields[state["intent"]])
    if state["intent"] == "profit":
        response += f"\nGross profit margin  {result['gross_profit_margin']}%"
    if state["intent"] in ("sales", "financial"):
        response += f"\nUnits sold  {result['total_units_sold']}\nPending payments  {result['pending_payment_count']}"
    if state["intent"] == "financial":
        for payment in result["payment_methods"]:
            response += f"\n{payment['method']}  {money(payment['amount_paise'])} ({payment['count']} payments)"
    return {"response": f"{title}\n\n{response}"}


def inventory_node(state, args, context):
    rows = tools.get_low_stock_products() if state["intent"] == "low_stock" else tools.get_inventory_status(
        args["query"]
    )
    return {"response": format_products(rows[:25], private=True) or "No matching inventory items."}


def report_generation_node(state, args, context):
    file = reports.generate_accounting_report(**args)
    return {"report": file, "response": "Your Excel accounting workbook is ready."}


def conversation_node(state, args, context):
    owner = config.MODE == "owner"
    if not owner and state["intent"] in ("greet", "menu"):
        menu = tools.get_gift_menu()
        intro = "Welcome to GiftSphere AI! What kind of gift are you looking for? Tell me in your own words."
        if state["intent"] == "menu":
            intro = "What kind of gift are you looking for? Tell me in your own words or choose a shortcut."
        if not any(option["intent"] in ("recommend", "search") for option in menu):
            intro += " There are no gift categories with stock right now."
        return {"response": intro + "\n" + " · ".join(option["label"] for option in menu),
                "card_intro": intro, "gift_menu": menu}
    if state["intent"] == "greet":
        response = "Welcome. What would you like to review about the business?"
    else:
        response = ("Ask for pending orders, inventory, revenue, gross profit or an Excel accounting report."
                    if owner else "I can help you find gifts, check stock, prepare an order or retrieve its status and invoice.")
    return {"response": response}


CUSTOMER_ROUTES = {
    "recommend": recommendation_node, "catalogue": catalogue_node, "budget": budget_node,
    "menu": conversation_node,
    "choose": choose_product_node, "search": product_search_node, "details": stock_check_node,
    "stock": stock_check_node, "add": order_collection_node, "set": order_collection_node,
    "remove": order_collection_node, "clear": order_collection_node, "bill": order_collection_node,
    "checkout": order_collection_node, "place_order": customer_confirmation_node,
    "orders": order_status_node, "invoice": invoice_node, "cancel": proposal_node,
}
OWNER_ROUTES = {
    "pending": owner_orders_node, "approved": owner_orders_node, "completed": owner_orders_node,
    "purchases": purchase_records_node, "payments": payment_queue_node,
    "approve": proposal_node, "reject": proposal_node,
    "verify": proposal_node, "complete": proposal_node, "adjust": proposal_node,
    "inventory": inventory_node, "low_stock": inventory_node, "invoices": invoice_node,
    "sales": accounting_node, "revenue": accounting_node, "profit": accounting_node,
    "financial": accounting_node,
    "best_sellers": accounting_node, "report": report_generation_node,
}


def dismiss_node(state, args, context):
    return {"proposal": None, "checkout": False, "checkout_quote": None, "response": "Action dismissed."}


def execute(node):
    def operation(state: AgentState, runtime: Runtime[Turn]):
        try:
            intent = state["intent"]
            if intent in tools.contracts():
                schema = tools.contracts()[intent][0]
                args = schema.model_validate(state["arguments"]).model_dump(exclude_unset=(
                    intent == "recommend"
                ))
            else:
                args = state["arguments"] if intent == "choose" else {}
            return node(state, args, runtime.context)
        except (BusinessError, PermissionError) as error:
            result = {"error": str(error)}
            if state["intent"] == "place_order":
                result.update(checkout=False, checkout_quote=None)
            return result
        except ValidationError as error:
            field = error.errors(include_input=False)[0]["loc"][-1]
            if field == "quantity":
                message = "Enter a positive whole number for the quantity."
            elif field in ("customer_name", "phone_number", "delivery_address"):
                message = "Enter a name, a valid phone number and a complete delivery address."
            else:
                message = "I couldn't use those details. Check the numbers or rephrase the request."
            return {"error": message}
        except Exception as error:
            LOGGER.error("Business operation %s failed (%s)", state["intent"], type(error).__name__)
            return {"error": "The operation could not finish. Please try again."}
    return operation


ADVISOR_INTENTS = {"greet", "help", "menu", "recommend", "catalogue", "budget", "search", "details", "stock"}
ACCOUNTING_INTENTS = {"sales", "revenue", "profit", "best_sellers", "report", "purchases", "invoices", "financial"}
COMMON_ROUTES = {"greet": conversation_node, "help": conversation_node,
                 "apply": apply_action_node, "dismiss": dismiss_node}
RECURSION_LIMIT = 10


def supervisor(state: AgentState, runtime: Runtime[Turn]):
    context = runtime.context
    if state.get("completed_tasks"):
        response = state.get("error") or state["agent_result"]
        result = {"next_agent": "FINISH", "response": response, "final_response": response}
        if not context.workflow_order_id:
            result["messages"] = [AIMessage(content=response)]
        return result
    if context.workflow_order_id:
        return {"next_agent": "owner_approval", "response": "", "error": "",
                "intent": context.event, "trusted_mode": config.MODE,
                "order_id": context.workflow_order_id, "order_workflow_id": context.thread_id,
                "thread_id": context.thread_id}
    update = classify_node(state, runtime)
    intent = update["intent"]
    allowed = OWNER_ROUTES if config.MODE == "owner" else CUSTOMER_ROUTES
    if intent not in allowed and intent not in COMMON_ROUTES:
        intent = "help"
    if intent in ADVISOR_INTENTS:
        next_agent = "gift_advisor"
    elif config.MODE == "owner" and intent in ACCOUNTING_INTENTS:
        next_agent = "accounting"
    else:
        next_agent = "sales"
    return {**update, "intent": intent, "next_agent": next_agent}


def agent_result(name, result):
    return {**result, "agent_result": result.get("response", ""), "completed_tasks": [name]}


def specialist(name, allowed_intents=None):
    def work(state: AgentState, runtime: Runtime[Turn]):
        intent = state["intent"]
        allowed = OWNER_ROUTES if config.MODE == "owner" else CUSTOMER_ROUTES
        node = ({**allowed, **COMMON_ROUTES}).get(intent)
        if node is None or (allowed_intents is not None and intent not in allowed_intents):
            raise PermissionError("This agent cannot perform the requested action.")
        if name == "accounting":
            config.require_owner()
        result = execute(node)(state, runtime)
        filters = result.get("customer_requirements")
        if filters is not None:
            result.update(recipient=filters.get("recipient"), occasion=filters.get("occasion"),
                          budget=filters.get("budget_paise"), preferences=filters.get("query"))
        if "order_items" in result:
            result["selected_products"] = list(result["order_items"])
        if name == "accounting":
            result["report_period"] = state["arguments"].get("period")
        return agent_result(name, result)
    return work


def owner_approval(state: AgentState, runtime: Runtime[Turn]):
    context = runtime.context
    order_id = context.workflow_order_id
    if context.event == "request_approval":
        # Always replay this interrupt in the same position. The committed owner decision
        # is read after resume, so a retry after a process crash cannot change the outcome.
        interrupt({"order_id": order_id, "status": "pending", "action": "owner approval"})
        config.require_owner()
    else:
        config.require_owner()
    _, order = database.order_workflow(order_id)
    status = order["order_status"]
    result = {"approval_status": status, "order_status": status, "payment_status": order["payment_status"]}
    if status == "approved":
        return {**result, "next_agent": "operations"}
    if status == "completed" and context.event in ("verify", "complete"):
        return {**result, "next_agent": "operations"}
    return {**agent_result("owner_approval", {**result, "response": f"Order #{order_id} is {status}."}),
            "next_agent": "supervisor"}


def invoice_result(order_id):
    with database.connection() as db:
        invoice_id = db.execute("SELECT invoice_id FROM invoices WHERE order_id = ?", (order_id,)).fetchone()[0]
    result = {"order_status": "completed", "invoice_id": invoice_id, "invoice_notice": ""}
    try:
        tools.get_owner_invoice(order_id)
        result["invoice_order"] = order_id
    except Exception as error:
        LOGGER.warning("PDF rendering failed (%s)", type(error).__name__)
        result["invoice_notice"] = " The sale is recorded. Request the invoice again to retry the PDF."
    return result


def operations(state: AgentState, runtime: Runtime[Turn]):
    config.require_owner()
    context = runtime.context
    order_id = context.workflow_order_id
    if context.event not in ("verify", "complete"):
        return agent_result("operations", {"response": f"Order #{order_id} approved. Awaiting simulated payment."})
    result = {}
    try:
        if context.event == "verify":
            method = context.action_arguments["method"]
            payment_id = database.verify_payment(order_id, method)
            result.update(payment_status="verified", payment_id=payment_id, payment_method=method)
        database.complete_sale(order_id)
        result.update(invoice_result(order_id))
        result["response"] = f"Order #{order_id} completed." + result.pop("invoice_notice")
    except BusinessError as error:
        result["error"] = ("Payment was recorded. " if "payment_id" in result else "") + str(error)
    return agent_result("operations", result)


def graph_definition():
    graph = StateGraph(AgentState, context_schema=Turn)
    graph.add_node("supervisor", supervisor)
    graph.add_node("gift_advisor", specialist("gift_advisor", ADVISOR_INTENTS))
    graph.add_node("sales", specialist("sales"))
    graph.add_node("owner_approval", owner_approval)
    graph.add_node("operations", operations)
    graph.add_node("accounting", specialist("accounting", ACCOUNTING_INTENTS))
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges("supervisor", lambda state: state["next_agent"], {
        "gift_advisor": "gift_advisor", "sales": "sales", "owner_approval": "owner_approval",
        "accounting": "accounting", "FINISH": END,
    })
    graph.add_conditional_edges("owner_approval", lambda state: state["next_agent"],
                                {"operations": "operations", "supervisor": "supervisor"})
    for node in ("gift_advisor", "sales", "operations", "accounting"):
        graph.add_edge(node, "supervisor")
    return graph


@contextmanager
def order_graph():
    with SqliteSaver.from_conn_string(str(config.checkpoint_path())) as saver:
        yield graph_definition().compile(checkpointer=saver)


def build_graph():
    # Streamlit caches this instance for the life of the server. The saver serializes
    # connection access by the server's session threads.
    connection = sqlite3.connect(config.checkpoint_path(), check_same_thread=False, timeout=10)
    return graph_definition().compile(checkpointer=SqliteSaver(connection))


def export_graph(path=None):
    mermaid = graph_definition().compile().get_graph().draw_mermaid()
    if path is not None:
        from pathlib import Path
        Path(path).write_text(mermaid, encoding="utf-8")
    return mermaid


def thread_config(key):
    return {"configurable": {"thread_id": key}, "recursion_limit": RECURSION_LIMIT}


@contextmanager
def lock_order(order_id):
    """Serialize checkpoints for the same order across local processes."""
    import os
    path = config.checkpoint_path().with_suffix(".lock")
    with path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(order_id)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock.seek(order_id)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)


def start_approval(graph, settings, order, key, session_id):
    snapshot = graph.get_state(settings)
    if not snapshot.values and order["order_status"] == "pending":
        context = Turn(session_id, key, "request_approval", workflow_order_id=order["order_id"])
        graph.invoke({"completed_tasks": []}, settings, context=context)
    elif snapshot.next and not snapshot.interrupts and snapshot.values.get("intent") == "request_approval":
        context = Turn(session_id, key, "request_approval", workflow_order_id=order["order_id"])
        graph.invoke(None, settings, context=context)
    return graph.get_state(settings)


def start_order_workflow(order_id, session_id):
    with lock_order(order_id), order_graph() as graph:
        key, order = database.order_workflow(order_id, session_id)
        start_approval(graph, thread_config(key), order, key, session_id)


def run_order_action(order_id, action, method=None):
    config.require_owner()
    if action not in ("approve", "reject", "verify", "complete"):
        raise BusinessError("Unknown order action.")
    with lock_order(order_id), order_graph() as graph:
        key, order = database.order_workflow(order_id)
        settings = thread_config(key)
        snapshot = start_approval(graph, settings, order, key, "")
        if action in ("approve", "reject"):
            database.transition(order_id, {"approve": "approved", "reject": "rejected"}[action])
        if snapshot.interrupts:
            if action in ("verify", "complete") and order["order_status"] not in ("approved", "completed"):
                raise BusinessError("Approve the order before verifying payment or completing the sale.")
            # The approval node has already begun on this thread. Resume the exact gate
            # before starting a later payment turn on the same workflow.
            context = Turn("", key, "request_approval", workflow_order_id=order_id)
            graph.invoke(Command(resume="owner decision recorded"), settings, context=context)
        if action in ("verify", "complete"):
            context = Turn("", key, action, action_arguments={"method": method}, workflow_order_id=order_id)
            result = graph.invoke({"completed_tasks": []}, settings, context=context)
            if result.get("error"):
                raise BusinessError(result["error"])
            if result.get("order_status") != "completed":
                raise BusinessError(result["final_response"])
            return order_id
    return None


def invoke(graph, context, message=None):
    if context.workflow_order_id is not None:
        raise PermissionError("Order workflows must use the order action entry point.")
    if config.MODE == "customer":
        tools.customer_session(context.session_id)
    if context.event == "chat" or message is not None:
        if not isinstance(message, str) or not 1 <= len(message.strip()) <= 2000:
            raise BusinessError("Enter a message between 1 and 2,000 characters.")
        payload = {"messages": [HumanMessage(content=message.strip())]}
    else:
        payload = {"messages": []}
    key = f"{config.MODE}:{context.session_id}:{context.thread_id}"
    return graph.invoke({**payload, "completed_tasks": []}, thread_config(key), context=context)
