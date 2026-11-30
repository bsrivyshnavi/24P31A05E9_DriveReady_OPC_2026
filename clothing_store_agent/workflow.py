from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver

from models import OrderState

from agents import (
    customer_agent,
    approval_node,
    confirmed_node,
    rejected_node
)


# Conditional router
def route_approval(state: OrderState):

    if state["approved"]:
        return "confirmed_node"

    return "rejected_node"


# Create graph
builder = StateGraph(OrderState)


# Add four nodes
builder.add_node(
    "customer_agent", customer_agent
)

builder.add_node(
    "approval_node", approval_node
)

builder.add_node(
    "confirmed_node", confirmed_node
)

builder.add_node(
    "rejected_node", rejected_node
)


# Add edges
builder.add_edge(START, "customer_agent")

builder.add_edge(
    "customer_agent",
    "approval_node"
)


# Conditional edge
builder.add_conditional_edges(
    "approval_node",
    route_approval,
    {
        "confirmed_node": "confirmed_node",
        "rejected_node": "rejected_node"
    }
)


builder.add_edge("confirmed_node", END)

builder.add_edge("rejected_node", END)


# Memory checkpointer
memory = InMemorySaver()


# Compile graph
graph = builder.compile(
    checkpointer=memory
)