
from langgraph.graph import (
    StateGraph,
    START,
    END
)

from langgraph.checkpoint.memory import (
    InMemorySaver
)

from models import OrderState

from agents import (
    customer_agent,
    approval_agent,
    confirmed_node,
    rejected_node
)

# ROUTER

def route_action(state):

    action = state.get("action", "chat")

    if action == "submit":
        return "approval"

    if action == "approve":
        return "confirmed"

    if action == "reject":
        return "rejected"

    return "customer"

# CREATE GRAPH

builder = StateGraph(OrderState)

# ADD NODES

builder.add_node(
    "customer",
    customer_agent
)

builder.add_node(
    "approval",
    approval_agent
)

builder.add_node(
    "confirmed",
    confirmed_node
)

builder.add_node(
    "rejected",
    rejected_node
)

# CONDITIONAL ROUTING

builder.add_conditional_edges(
    START,
    route_action,
    {
        "customer": "customer",
        "approval": "approval",
        "confirmed": "confirmed",
        "rejected": "rejected"
    }
)

# END CONNECTIONS

builder.add_edge("customer", END)
builder.add_edge("approval", END)
builder.add_edge("confirmed", END)
builder.add_edge("rejected", END)

# CONVERSATION MEMORY

memory = InMemorySaver()

# COMPILE GRAPH

graph = builder.compile(
    checkpointer=memory
)