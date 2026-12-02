from typing import TypedDict, Literal, Optional
from pydantic import BaseModel, Field

class ClothingOrder(BaseModel):

    customer_name: Optional[str] = None

    product: Optional[str] = None

    size: Optional[
        Literal["XS", "S", "M", "L", "XL", "XXL"]
    ] = None

    color: Optional[str] = None

    quantity: Optional[int] = Field(
        default=None,
        gt=0
    )

class TeamState(TypedDict, total=False):

    # Writes: main.py
    # Reads: Customer Agent
    message: str

    # Writes: main.py
    # Reads: Customer Agent
    history: list[str]

    # Writes: Customer Agent
    # Reads: Inventory Agent, Order Agent
    order: dict

    # Writes: Customer Agent
    # Reads: Workflow router, main.py
    customer_done: bool

    # Writes: Inventory Agent
    # Reads: Workflow router, Order Agent
    available: bool

    # Writes: Inventory Agent
    # Reads: Order Agent, main.py
    total_price: int

    # Writes: Order Agent
    # Reads: main.py
    approved: bool

    # Writes: Order Agent
    # Reads: main.py
    saved: bool

    # Writes: All three agents
    # Reads: main.py
    response: str