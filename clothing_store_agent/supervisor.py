import logging

from models import TeamState

logger = logging.getLogger("clothing_team")


def supervisor(state: TeamState):

    logger.info("SUPERVISOR: Checking state")

    # Rule 1: Process customer order
    if not state.get("customer_done", False):
        next_agent = "customer_agent"

    # Rule 2: Check inventory
    elif not state.get("inventory_done", False):
        next_agent = "inventory_agent"

    # Rule 3: Stop if product is unavailable
    elif not state.get("available", False):
        next_agent = "FINISH"

    # Rule 4: Request approval
    elif not state.get("order_done", False):
        next_agent = "order_agent"

    # Rule 5: Finish the workflow
    else:
        next_agent = "FINISH"

    logger.info(
        f"SUPERVISOR: Routing to {next_agent}"
    )

    return {"next_agent": next_agent}