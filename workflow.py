from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver

from models import OrderState

from agents import (
    customer_agent,
    approval_agent,
    confirmed_node,
    rejected_node
)

# ENTRY ROUTER

def entry_router(state):

    if state.get("submit_requested"):
        return "approval"

    return "customer"

# APPROVAL ROUTER

def approval_router(state):

    if state.get("approved"):
        return "confirmed"

    return "rejected"

# CREATE GRAPH

builder = StateGraph(OrderState)

# ADD NODES

builder.add_node(
    "customer_agent",
    customer_agent
)

builder.add_node(
    "approval_agent",
    approval_agent
)

builder.add_node(
    "confirmed_node",
    confirmed_node
)

builder.add_node(
    "rejected_node",
    rejected_node
)

# ENTRY CONDITIONAL EDGES

builder.add_conditional_edges(
    START,
    entry_router,
    {
        "customer": "customer_agent",
        "approval": "approval_agent"
    }
)

# CUSTOMER AGENT EDGE

builder.add_edge(
    "customer_agent",
    END
)

# APPROVAL CONDITIONAL EDGES

builder.add_conditional_edges(
    "approval_agent",
    approval_router,
    {
        "confirmed": "confirmed_node",
        "rejected": "rejected_node"
    }
)

# END EDGES

builder.add_edge(
    "confirmed_node",
    END
)

builder.add_edge(
    "rejected_node",
    END
)

# MEMORY

memory = InMemorySaver()

# COMPILE GRAPH

graph = builder.compile(
    checkpointer=memory
)