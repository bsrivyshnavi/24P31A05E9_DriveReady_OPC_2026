import csv
import os
import logging

from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langgraph.types import interrupt

from models import ClothingOrder, TeamState


load_dotenv()


# Configure logging
logging.basicConfig(
    filename="team.log",
    level=logging.INFO,
    format="%(asctime)s - %(message)s",
    encoding="utf-8"
)

logger = logging.getLogger("clothing_team")


# Configure LLM
llm = ChatGroq(
    model="openai/gpt-oss-20b",
    temperature=0
)


# Sample inventory
INVENTORY = {
    ("shirt", "black", "M"): {
        "stock": 20, "price": 799
    },
    ("shirt", "white", "L"): {
        "stock": 15, "price": 799
    },
    ("t-shirt", "black", "M"): {
        "stock": 25, "price": 499
    },
    ("jeans", "blue", "L"): {
        "stock": 10, "price": 1299
    },
    ("hoodie", "grey", "XL"): {
        "stock": 5, "price": 1499
    }
}


# Save order function
def save_order(order, total_price):

    file_exists = (
        os.path.exists("orders.csv")
        and os.path.getsize("orders.csv") > 0
    )

    record = {
        **order,
        "total_price": total_price
    }

    with open(
        "orders.csv",
        "a",
        newline="",
        encoding="utf-8"
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=[
                "customer_name",
                "product",
                "size",
                "color",
                "quantity",
                "total_price"
            ]
        )

        if not file_exists:
            writer.writeheader()

        writer.writerow(record)

    logger.info("ORDER: Saved successfully")


# AGENT 1: Customer Service Agent
def customer_agent(state: TeamState):

    logger.info("CUSTOMER: Processing message")

    structured_llm = llm.with_structured_output(
        ClothingOrder
    )

    order = structured_llm.invoke(
        "Extract clothing order details. "
        "Use singular product names such as "
        "shirt, t-shirt, jeans and hoodie. "
        "Do not invent missing details.\n"
        + state["message"]
    )

    logger.info("CUSTOMER: Order extracted")

    return {
        "order": order.model_dump(),
        "customer_done": True
    }


# AGENT 2: Inventory Agent
def inventory_agent(state: TeamState):

    logger.info("INVENTORY: Checking stock")

    order = state["order"]

    key = (
        order["product"].lower().strip(),
        order["color"].lower().strip(),
        order["size"].upper()
    )

    item = INVENTORY.get(key)

    if item is None:

        logger.info("INVENTORY: Product unavailable")

        return {
            "inventory_done": True,
            "available": False,
            "total_price": 0,
            "response": "Requested item is unavailable."
        }

    if order["quantity"] > item["stock"]:

        logger.info("INVENTORY: Insufficient stock")

        return {
            "inventory_done": True,
            "available": False,
            "total_price": 0,
            "response": "Sorry, insufficient stock."
        }

    total = item["price"] * order["quantity"]

    logger.info(
        f"INVENTORY: Available, total={total}"
    )

    return {
        "inventory_done": True,
        "available": True,
        "total_price": total
    }


# AGENT 3: Order Management Agent
def order_agent(state: TeamState):

    # Defensive rule
    if not state.get("available", False):

        return {
            "order_done": True,
            "approved": False,
            "saved": False,
            "response": "Order cannot be processed."
        }

    decision = interrupt({
        "order": state["order"],
        "total_price": state["total_price"],
        "question": "Approve this order?"
    })

    approved = decision.strip().lower() == "yes"

    logger.info(f"ORDER: Approved={approved}")

    if approved:

        save_order(
            state["order"],
            state["total_price"]
        )

        return {
            "approved": True,
            "saved": True,
            "order_done": True,
            "response": "Your order is confirmed!"
        }

    return {
        "approved": False,
        "saved": False,
        "order_done": True,
        "response": "Your order has been rejected."
    }