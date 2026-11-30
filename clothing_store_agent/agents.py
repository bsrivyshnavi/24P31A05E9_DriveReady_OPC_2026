import csv
import os

from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langgraph.types import interrupt

from models import ClothingOrder, OrderState


load_dotenv()

llm = ChatGroq(
    model="openai/gpt-oss-20b",
    temperature=0
)


# Save approved order into CSV
def save_order(order):

    file_exists = (
        os.path.exists("orders.csv")
        and os.path.getsize("orders.csv") > 0
    )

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
                "quantity"
            ]
        )

        if not file_exists:
            writer.writeheader()

        writer.writerow(order)


# Node 1: Customer Service Agent
def customer_agent(state: OrderState):

    structured_llm = llm.with_structured_output(
        ClothingOrder
    )

    order = structured_llm.invoke(
        "Extract the clothing order details "
        "from the following customer message:\n"
        + state["message"]
    )

    return {
        "order": order.model_dump()
    }


# Node 2: Human Approval
def approval_node(state: OrderState):

    decision = interrupt({
        "question": "Do you approve this order?",
        "order": state["order"]
    })

    approved = decision.strip().lower() == "yes"

    if approved:
        save_order(state["order"])

    return {
        "approved": approved
    }


# Node 3: Confirmed Order
def confirmed_node(state: OrderState):

    return {
        "response": "Your clothing order is confirmed!"
    }


# Node 4: Rejected Order
def rejected_node(state: OrderState):

    return {
        "response": "Your clothing order is rejected."
    }