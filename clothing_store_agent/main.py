from uuid import uuid4

from langgraph.types import Command

from workflow import graph
from agents import INVENTORY

# Display clothing menu
def show_menu():

    print("\n----- CLOTHING MENU -----")

    for index, (key, item) in enumerate(
        INVENTORY.items(),
        start=1
    ):

        product, color, size = key

        print(
            f"{index}. {color.title()} "
            f"{product.title()} ({size}) "
            f"- Rs.{item['price']}"
        )

    print("\nWhat would you like to purchase?")

# Conversation memory
history = []

print("=" * 45)
print("WELCOME TO CLOTHING STORE AI")
print("=" * 45)

print("Agent: Hello! Welcome to our clothing store.")

show_menu()

while True:

    message = input("\nCustomer: ").strip()

    if not message:
        continue

    # Exit
    if message.lower() == "exit":

        print("Agent: Thank you for visiting!")
        break

    # Greetings
    if message.lower() in [
        "hi",
        "hii",
        "hello",
        "hey",
        "good morning",
        "good evening"
    ]:

        print(
            "Agent: Welcome to our clothing store!"
        )

        show_menu()
        continue

    # Display menu
    if message.lower() in [
        "menu",
        "show menu",
        "show products"
    ]:

        show_menu()
        continue

    # Thanks
    if message.lower() in [
        "thanks",
        "thank you"
    ]:

        print("Agent: You're welcome!")
        continue

    # Cancel current order
    if message.lower() == "cancel":

        history.clear()

        print(
            "Agent: Your current order is cancelled."
        )

        continue

    # Support menu number selection
    if not history and message in [
        "1", "2", "3", "4", "5"
    ]:

        product, color, size = list(
            INVENTORY.keys()
        )[int(message) - 1]

        message = (
            f"I want {color} {product} "
            f"in size {size}."
        )

    # Remember customer message
    history.append(
        "Customer: " + message
    )

    # Unique thread ID
    config = {
        "configurable": {
            "thread_id": str(uuid4())
        },
        "recursion_limit": 25
    }

    try:

        # Start workflow
        result = graph.invoke(
            {
                "message": message,
                "history": history.copy(),
                "customer_done": False,
                "available": False,
                "saved": False,
                "response": ""
            },
            config=config
        )

        # Ask for missing details
        if not result.get(
            "customer_done",
            False
        ):

            response = result.get(
                "response",
                "Please provide more details."
            )

            print("Agent:", response)

            history.append(
                "Agent: " + response
            )

            continue

        # Check human approval
        if result.get("__interrupt__"):

            approval = result[
                "__interrupt__"
            ][0].value

            print("\n----- ORDER DETAILS -----")

            for key, value in approval[
                "order"
            ].items():

                print(f"{key}: {value}")

            print(
                "Total price: Rs.",
                approval["total_price"]
            )

            print(
                "\nAgent: Waiting for owner approval."
            )

            decision = input(
                "Owner approval (yes/no): "
            ).strip().lower()

            while decision not in ["yes", "no"]:

                decision = input(
                    "Please enter yes or no: "
                ).strip().lower()

            # Resume interrupted workflow
            result = graph.invoke(
                Command(resume=decision),
                config=config
            )

        # Display final response
        print(
            "\nAgent:",
            result.get(
                "response",
                "Process completed."
            )
        )

        # Clear memory after finishing
        history.clear()

    except Exception as error:

        print(
            "Error:",
            type(error).__name__
        )

        print(str(error))

        print(
            "Agent: Unable to process your request. "
            "Please try again."
        )

        # Remove failed input
        if history:
            history.pop()