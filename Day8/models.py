from typing import TypedDict, Literal
from pydantic import BaseModel, Field


class ClothingOrder(BaseModel):
    customer_name: str
    product: str
    size: Literal["XS", "S", "M", "L", "XL", "XXL"]
    color: str
    quantity: int = Field(gt=0)


class TeamState(TypedDict, total=False):

    # Writes: main.py
    # Reads: Customer Agent
    message: str

    # Writes: Customer Agent
    # Reads: Inventory Agent, Order Agent
    order: dict

    # Writes: Customer Agent
    # Reads: Supervisor
    customer_done: bool

    # Writes: Inventory Agent
    # Reads: Supervisor
    inventory_done: bool

    # Writes: Inventory Agent
    # Reads: Supervisor, Order Agent
    available: bool

    # Writes: Inventory Agent
    # Reads: Order Agent, main.py
    total_price: int

    # Writes: Order Agent
    # Reads: Supervisor, main.py
    approved: bool

    # Writes: Order Agent
    # Reads: Supervisor
    saved: bool

    # Writes: Order Agent
    # Reads: Supervisor
    order_done: bool

    # Writes: Supervisor
    # Reads: Workflow router
    next_agent: str

    # Writes: Customer Agent, Inventory Agent,
    #         Order Agent, Supervisor
    # Reads: main.py
    response: str