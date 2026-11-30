from pydantic import BaseModel, Field
from typing import TypedDict, Literal


# Pydantic hand-off model
class ClothingOrder(BaseModel):
    customer_name: str
    product: str
    size: Literal["XS", "S", "M", "L", "XL", "XXL"]
    color: str
    quantity: int = Field(gt=0)


# LangGraph state
class OrderState(TypedDict, total=False):
    message: str
    order: dict
    approved: bool
    response: str