
import os
import json
import logging

from uuid import uuid4
from decimal import Decimal, InvalidOperation
from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_core.messages import (
    SystemMessage,
    AIMessage
)

from models import CustomerResponse
from products import PRODUCTS
from tools import save_order, send_email

load_dotenv()


# LOGGING

logging.basicConfig(
    filename="team.log",
    level=logging.INFO,
    format="%(asctime)s - %(message)s"
)


# LLM CONFIGURATION

llm = ChatGroq(
    api_key=os.getenv("GROQ_API_KEY"),
    model="openai/gpt-oss-20b",
    temperature=0.3,
    max_retries=3
)

structured_llm = llm.with_structured_output(
    CustomerResponse
)


# SYSTEM PROMPT

SYSTEM_PROMPT = """
You are GiftSphere, an intelligent AI assistant
for a customized gift store.

Understand the customer's actual message and
generate natural and relevant responses.

Never simply repeat the customer's message.

RESPONSIBILITIES:

1. Welcome customers naturally.
2. Answer customer questions.
3. Clarify customer doubts.
4. Recommend gifts for any occasion.
5. Understand the recipient and occasion.
6. Suggest creative gift combinations.
7. Help customers personalize their gifts.
8. Generate personalized greeting messages.
9. Help customize gift boxes, themes, colours,
   ribbons, cards and packaging.
10. Respond in the customer's language.
11. Ask only for missing information.
12. Do not repeatedly ask for details that
    the customer has already provided.
13. Continue conversations even after an
    order has been confirmed.

GREETING RULES:

When the customer says Hi, Hello or similar:

- Welcome them to GiftSphere.
- Display available gift options.
- Ask what kind of gift they are looking for.
- Do not display prices in the initial menu
  unless the customer asks for them.

PRICE RULES:

- Provide prices whenever the customer asks.
- Use actual prices from the catalogue.
- Never invent product prices.
- Never refuse to provide available prices.
- Never require order confirmation to
  reveal prices.
- Explain prices clearly in Indian Rupees.
- Use the calculated base total provided
  in the current order information.
- Do not calculate or invent extra charges.
- If customization or packaging charges
  are unknown, clearly mention that.
- Show the order summary and price before
  asking the customer to type /confirm.
- When the customer only asks about a price,
  do not modify their existing order.
- If a price is unavailable, explain that
  the owner needs to provide a quotation.

ORDER RULES:

- Use only products in the available catalogue.
- Use exact catalogue product names.
- Never invent products.
- Do not treat recommendations as orders.
- Update orders only when requested.
- Ask for quantity and customization.
- Ask for the customer's name if missing.
- Preserve existing order details unless
  the customer requests a change.
- If the customer requests a new order,
  replace the old draft.
- If the customer says add, append the item.
- If a quantity changes, replace that quantity.
- Return the complete active order whenever
  the action is update_order.
- Use conversation for general questions.
- Use cancel_order for cancellation.
- Never claim that the owner approved an order.
- Ask the customer to type /confirm only
  after reviewing their order and price.
- Completed orders are not part of the
  current active order.

Be friendly, creative, clear and professional.
"""


# AVAILABLE PRODUCTS

def get_available_products():

    return {
        name: details
        for name, details in PRODUCTS.items()
        if details.get("stock", 1) > 0
    }


# AUTOMATIC PRICE CALCULATION

def calculate_total(items):

    total = Decimal("0")

    for item in items:

        product = PRODUCTS.get(
            item["product"], {}
        )

        price = product.get("price")

        if price is None:
            return None

        try:

            price = Decimal(str(price))
            quantity = int(item["quantity"])

            if not price.is_finite():
                return None

            if price < 0 or quantity < 1:
                return None

            total += price * quantity

        except (
            InvalidOperation,
            ValueError,
            TypeError
        ):

            return None

    return total


# GENERATE ORDER SUMMARY

def generate_order_summary(items):

    lines = []

    for item in items:

        product_name = item["product"]
        quantity = item["quantity"]

        product = PRODUCTS.get(
            product_name, {}
        )

        price = product.get("price")

        lines.append(
            f"{product_name} x {quantity}"
        )

        if price is not None:

            try:

                unit_price = Decimal(str(price))
                subtotal = unit_price * quantity

                if (
                    unit_price.is_finite()
                    and unit_price >= 0
                ):

                    lines.append(
                        f"Price per item: ₹{unit_price:.2f}"
                    )

                    lines.append(
                        f"Subtotal: ₹{subtotal:.2f}"
                    )

                else:

                    lines.append("Price unavailable")

            except (InvalidOperation, TypeError):

                lines.append("Price unavailable")

        else:

            lines.append("Price unavailable")

        customization = item.get(
            "customization", ""
        )

        if customization:

            lines.append(
                f"Customization: {customization}"
            )

        lines.append("")

    total = calculate_total(items)

    if total is not None:

        lines.append(
            f"Total product amount: ₹{total:.2f}"
        )

        lines.append(
            "Additional customization and packaging "
            "charges, if applicable, are subject "
            "to the owner's quotation."
        )

    else:

        lines.append(
            "The owner needs to provide a price quote."
        )

    return "\n".join(lines)


# AGENT 1: CUSTOMER SERVICE AGENT

def customer_agent(state):

    logging.info("Customer agent activated")

    pending = state.get("status") == "pending"

    current_order = {
        "customer_name": state.get(
            "customer_name", ""
        ),
        "occasion": state.get(
            "occasion", ""
        ),
        "items": state.get(
            "items", []
        ),
        "box_customization": state.get(
            "box_customization", ""
        ),
        "status": state.get(
            "status", "draft"
        )
    }

    available_products = get_available_products()

    total = calculate_total(
        current_order["items"]
    )

    # PROVIDE PRODUCT AND ORDER DETAILS TO LLM

    prompt = (
        SYSTEM_PROMPT
        + "\nAvailable Products:\n"
        + json.dumps(
            available_products,
            default=str
        )
        + "\nCurrent Order:\n"
        + json.dumps(
            current_order,
            default=str
        )
        + "\nCalculated Current Order Base Total:\n"
        + (
            f"INR {total:.2f}"
            if total is not None
            else "Price unavailable"
        )
    )

    # GENERATE AI RESPONSE

    response = structured_llm.invoke([
        SystemMessage(content=prompt),
        *state.get("messages", [])[-20:]
    ])

    reply = response.reply

    updates = {
        "reply": reply,
        "messages": [
            AIMessage(content=reply)
        ]
    }

    # PREVENT CHANGES TO PENDING ORDERS

    if pending:

        if response.action != "conversation":

            reply = (
                "Your order is waiting for owner "
                "approval. You can modify it after "
                "the owner makes a decision."
            )

            return {
                "reply": reply,
                "messages": [
                    AIMessage(content=reply)
                ]
            }

        return updates

    # UPDATE CUSTOMER ORDER

    if response.action == "update_order":

        items = [
            item.model_dump()
            for item in response.items
            if item.product in available_products
        ]

        if not items:

            reply = (
                "Please select a gift from "
                "our available products."
            )

            return {
                "reply": reply,
                "messages": [
                    AIMessage(content=reply)
                ]
            }

        # CHECK AVAILABLE STOCK

        quantities = {}

        for item in items:

            product_name = item["product"]

            quantities[product_name] = (
                quantities.get(product_name, 0)
                + item["quantity"]
            )

        for product_name, quantity in quantities.items():

            stock = PRODUCTS[product_name].get("stock")

            if stock is not None and quantity > stock:

                reply = (
                    f"Only {stock} units of "
                    f"{product_name} are available. "
                    "Please reduce the quantity."
                )

                return {
                    "reply": reply,
                    "messages": [
                        AIMessage(content=reply)
                    ]
                }

        updates.update({
            "customer_name": response.customer_name,
            "occasion": response.occasion,
            "items": items,
            "box_customization":
                response.box_customization,
            "status": "draft",
            "approved": False,
            "order_id": ""
        })

        # DISPLAY ORDER PRICE BEFORE CONFIRMATION

        reply = (
            response.reply
            + "\n\nORDER SUMMARY\n\n"
            + generate_order_summary(items)
        )

        if (
            response.customer_name
            and calculate_total(items) is not None
        ):

            reply += (
                "\n\nReview your order and type "
                "/confirm when you are ready."
            )

        updates["reply"] = reply

        updates["messages"] = [
            AIMessage(content=reply)
        ]

    # CANCEL ORDER

    elif response.action == "cancel_order":

        updates.update({
            "customer_name": "",
            "occasion": "",
            "items": [],
            "box_customization": "",
            "order_id": "",
            "approved": False,
            "status": "cancelled"
        })

    return updates


# AGENT 2: APPROVAL AGENT

def approval_agent(state):

    logging.info("Approval agent activated")

    if state.get("status") == "pending":

        return {
            "reply": (
                "Your order is already waiting "
                "for owner approval."
            )
        }

    if not state.get("items"):

        return {
            "approved": False,
            "status": "incomplete",
            "reply": "Please select your gifts first."
        }

    if not state.get("customer_name"):

        return {
            "approved": False,
            "status": "incomplete",
            "reply": "Please provide your name."
        }

    # VERIFY PRODUCT PRICES

    total = calculate_total(
        state["items"]
    )

    if total is None:

        return {
            "approved": False,
            "status": "incomplete",
            "reply": (
                "A product price is unavailable. "
                "Please obtain a quotation from "
                "the owner before confirming."
            )
        }

    order_id = uuid4().hex[:10]

    reply = (
        f"Your order {order_id} has been submitted."
        f"\n\nTotal product amount: ₹{total:.2f}"
        "\n\nPlease wait for owner approval."
    )

    return {
        "order_id": order_id,
        "approved": False,
        "status": "pending",
        "reply": reply,
        "messages": [
            AIMessage(content=reply)
        ]
    }


# AGENT 3: ORDER STORAGE AGENT

def confirmed_node(state):

    logging.info("Order storage agent activated")

    if state.get("status") not in [
        "pending",
        "storage_failed"
    ]:

        return {
            "reply": "This order is no longer pending."
        }

    if not state.get("approved"):

        return {
            "reply": "Owner approval is required."
        }

    total = calculate_total(
        state.get("items", [])
    )

    # SAVE ORDER IN GOOGLE SHEETS

    try:

        save_order(state)

    except Exception:

        logging.exception(
            "Google Sheets storage failed"
        )

        reply = (
            "Your order was approved, but saving "
            "failed. The owner can retry saving it."
        )

        return {
            "status": "storage_failed",
            "reply": reply,
            "messages": [
                AIMessage(content=reply)
            ]
        }

    # SEND EMAIL NOTIFICATION

    email_sent = True

    try:

        send_email(state)

    except Exception:

        email_sent = False

        logging.exception(
            "Email notification failed"
        )

    reply = (
        f"Thank you, {state['customer_name']}!"
        f"\n\nYour order {state['order_id']} "
        "has been successfully confirmed."
    )

    if total is not None:

        reply += (
            f"\n\nTotal product amount: ₹{total:.2f}"
        )

    reply += (
        "\n\nThank you for choosing GiftSphere!"
    )

    if not email_sent:

        reply += (
            "\nThe administrator's email "
            "notification could not be sent."
        )

    # CLEAR COMPLETED ORDER DETAILS

    return {
        "reply": reply,
        "messages": [
            AIMessage(content=reply)
        ],
        "status": "confirmed",
        "items": [],
        "customer_name": "",
        "occasion": "",
        "box_customization": "",
        "approved": False
    }


# REJECTED ORDER

def rejected_node(state):

    if state.get("status") != "pending":

        return {
            "reply": "This order is no longer pending."
        }

    reply = (
        "Your order was declined by the owner. "
        "You can modify your gifts and "
        "submit the order again."
    )

    return {
        "approved": False,
        "status": "rejected",
        "reply": reply,
        "messages": [
            AIMessage(content=reply)
        ]
    }
