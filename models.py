
from typing import TypedDict, Annotated, Literal
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, Field


class GiftItem(BaseModel):

    product: str
    quantity: int = Field(ge=1)
    customization: str = ""


class CustomerResponse(BaseModel):

    reply: str

    action: Literal[
        "conversation",
        "update_order",
        "cancel_order"
    ]

    customer_name: str = ""
    occasion: str = ""

    items: list[GiftItem] = Field(
        default_factory=list
    )

    box_customization: str = ""


class OrderState(TypedDict, total=False):

    messages: Annotated[
        list[BaseMessage],
        add_messages
    ]

    customer_name: str
    occasion: str
    items: list[dict]
    box_customization: str

    reply: str
    action: str

    order_id: str
    approved: bool
    status: str
    chat_id: int
