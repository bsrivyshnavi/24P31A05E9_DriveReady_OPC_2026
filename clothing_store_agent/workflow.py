from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver

from models import TeamState

from agents import (
    customer_agent,
    inventory_agent,
    order_agent
)

from supervisor import supervisor


# Routing function
def route_agent(state: TeamState):

    return state["next_agent"]


# Create graph
builder = StateGraph(TeamState)


# Add supervisor
builder.add_node("supervisor", supervisor)


# Add three agents
builder.add_node("customer_agent", customer_agent)
builder.add_node("inventory_agent", inventory_agent)
builder.add_node("order_agent", order_agent)


# Start with supervisor
builder.add_edge(START, "supervisor")


# Supervisor routing
builder.add_conditional_edges(
    "supervisor",
    route_agent,
    {
        "customer_agent": "customer_agent",
        "inventory_agent": "inventory_agent",
        "order_agent": "order_agent",
        "FINISH": END
    }
)


# Every agent returns to supervisor
builder.add_edge("customer_agent", "supervisor")
builder.add_edge("inventory_agent", "supervisor")
builder.add_edge("order_agent", "supervisor")


# Memory
memory = InMemorySaver()


# Compile
graph = builder.compile(checkpointer=memory)