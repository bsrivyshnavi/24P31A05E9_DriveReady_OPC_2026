from decimal import Decimal
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, ConfigDict, Field, field_validator

OrderStatus = Literal["pending", "approved", "rejected", "cancelled", "completed"]
PaymentStatus = Literal["unpaid", "verified"]
CustomerIntent = Literal["greet", "catalogue", "budget", "search", "recommend", "details", "stock", "add", "choose",
                         "set", "remove", "clear", "bill", "checkout", "orders",
                         "invoice", "cancel", "help"]
OwnerIntent = Literal["greet", "pending", "approved", "completed", "purchases", "payments",
                      "approve", "reject", "verify", "complete",
                      "sales", "revenue", "profit", "report", "inventory", "adjust",
                      "low_stock", "best_sellers", "invoices", "help"]
Quantity = Annotated[int, Field(strict=True, gt=0, le=1000000)]
Paise = Annotated[int, Field(strict=True, ge=0, le=1000000000)]
ProductID = Annotated[str, Field(min_length=1, max_length=32)]
Period = Literal["day", "week", "month", "all", "custom"]
PaymentMethod = Literal["Cash", "UPI", "Bank transfer", "Card"]
OrderID = Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CustomerDetails(StrictInput):
    customer_name: str = Field(min_length=1, max_length=100)
    phone_number: str = Field(min_length=7, max_length=25, pattern=r"^[+0-9 ()-]+$")
    delivery_address: str = Field(min_length=5, max_length=500)

    @field_validator("phone_number")
    @classmethod
    def validate_phone(cls, value):
        if not 7 <= sum(character.isdigit() for character in value) <= 15:
            raise ValueError("Enter a phone number with 7 to 15 digits.")
        return value


class Product(StrictInput):
    product_id: ProductID
    product_name: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    occasion: str = Field(default="", max_length=160)
    selling_price_paise: Paise
    purchase_cost_paise: Paise
    stock_quantity: int = Field(strict=True, ge=0, le=1000000)
    tax_rate: Decimal = Field(ge=0, le=100, decimal_places=2)
    active: bool = True
    recipients: str = Field(default="", max_length=200)
    featured: bool = False


class OrderItem(StrictInput):
    product_id: ProductID
    quantity: Quantity


class Order(BaseModel):
    order_id: OrderID
    customer_id: int
    total_amount_paise: int
    order_status: OrderStatus
    payment_status: PaymentStatus


class Invoice(BaseModel):
    invoice_id: int
    invoice_number: str
    order_id: OrderID
    customer_id: int
    total_amount_paise: int


class Payment(StrictInput):
    order_id: OrderID
    payment_method: PaymentMethod


class SalesRecord(BaseModel):
    order_id: OrderID
    invoice_id: int
    taxable_sales_paise: int
    tax_amount_paise: int
    invoice_total_paise: int
    cost_of_goods_sold_paise: int
    gross_profit_paise: int


class AgentState(TypedDict, total=False):
    """Conversation and order state. Money fields are integer paise.

    The supervisor reads messages, sets routing and process identity, and writes the final
    response. Gift Advisor owns recipient, occasion, budget, preferences and product results.
    Sales owns cart, quote and order references. Delivery details enter Sales through runtime
    context and live in the business database. Owner Approval reads the persisted decision.
    Operations reads approval and writes payment, sale and invoice results. Accounting owns
    report period and export results. All agents report their output and completion to the
    supervisor. Runtime process configuration is the authority for permissions.
    """
    messages: Annotated[list[AnyMessage], add_messages]
    session_id: str
    conversation_id: str
    thread_id: str
    trusted_mode: Literal["customer", "owner"]
    intent: str
    next_agent: Literal["gift_advisor", "sales", "owner_approval", "operations", "accounting", "FINISH"]
    arguments: dict
    customer_requirements: dict
    recipient: str | None
    occasion: str | None
    budget: int | None
    preferences: str | None
    selected_products: list[str]
    customer_details: CustomerDetails
    last_product: str | None
    order_items: dict[str, int]
    subtotal: int
    discount: int
    tax_amount: int
    total_amount: int
    order_id: int | None
    order_workflow_id: str
    order_status: OrderStatus
    approval_status: OrderStatus
    payment_status: PaymentStatus
    payment_method: PaymentMethod
    payment_id: int
    invoice_id: int
    agent_result: str
    report_period: Period
    completed_tasks: list[str]
    final_response: str
    proposal: dict | None
    report: str | None
    invoice_order: int | None
    checkout: bool
    checkout_quote: dict | None
    response: str
    error: str
    notice: str
    products: list[dict]
    card_intro: str | None
    pending_selection: dict | None
    gift_menu: list[dict]
    recommendation_history: list[str]
