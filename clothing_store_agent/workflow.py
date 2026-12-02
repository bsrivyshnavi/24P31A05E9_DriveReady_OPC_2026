from langgraph.graph import StateGraph, START, END

from langgraph.checkpoint.memory import InMemorySaver

from models import TeamState

from agents import (
    customer_agent,
    inventory_agent,
    order_agent
)

# Route after Customer Agent
def route_customer(state: TeamState):

    if state.get("customer_done", False):

        return "inventory_agent"

    return "FINISH"

# Route after Inventory Agent
def route_inventory(state: TeamState):

    if state.get("available", False):

        return "order_agent"

    return "FINISH"

# Create graph
builder = StateGraph(TeamState)

# Add three agents
builder.add_node(
    "customer_agent",
    customer_agent
)

builder.add_node(
    "inventory_agent",
    inventory_agent
)

builder.add_node(
    "order_agent",
    order_agent
)

# Start with Customer Agent
builder.add_edge(
    START,
    "customer_agent"
)

# Customer Agent conditional routing
builder.add_conditional_edges(
    "customer_agent",
    route_customer,
    {
        "inventory_agent": "inventory_agent",
        "FINISH": END
    }
)

# Inventory Agent conditional routing
builder.add_conditional_edges(
    "inventory_agent",
    route_inventory,
    {
        "order_agent": "order_agent",
        "FINISH": END
    }
)

# End after Order Agent
builder.add_edge(
    "order_agent",
    END
)

# Memory checkpointer
memory = InMemorySaver()

# Compile graph
graph = builder.compile(
    checkpointer=memory
)