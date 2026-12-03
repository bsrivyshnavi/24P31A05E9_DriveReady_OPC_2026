from uuid import uuid4
from langchain_core.messages import HumanMessage

from workflow import graph

config = {
    "configurable": {
        "thread_id": uuid4().hex
    },
    "recursion_limit": 10
}

print("=" * 50)
print("      CUSTOMIZED GIFT STORE AI AGENT")
print("=" * 50)

print("\nAgent: Welcome to our gift store!")
print("Agent: How can I help you today?")

print("\nAvailable commands:")
print("/confirm - Submit current order")
print("/order   - View current order")
print("/new     - Start a new conversation")
print("/exit    - Exit the chatbot\n")

while True:

    user_message = input("Customer: ").strip()

    if not user_message:
        continue

    if user_message.lower() == "/exit":

        print("Agent: Thank you for visiting!")
        break

    if user_message.lower() == "/new":

        config["configurable"]["thread_id"] = (
            uuid4().hex
        )

        print("\nAgent: Starting a new conversation.")
        continue

    if user_message.lower() == "/order":

        state = graph.get_state(config).values

        items = state.get("items", [])

        if not items:

            print("\nAgent: Your order is empty.\n")
            continue

        print("\n----- CURRENT ORDER -----")

        print(
            "Customer:",
            state.get("customer_name", "")
        )

        for item in items:

            print(
                item["product"],
                "x",
                item["quantity"]
            )

            print(
                "Customization:",
                item["customization"]
            )

        print(
            "Gift Box:",
            state.get("box_customization", "")
        )

        print("-------------------------\n")
        continue

    try:

        if user_message.lower() == "/confirm":

            result = graph.invoke(
                {
                    "submit_requested": True
                },
                config=config
            )

        else:

            result = graph.invoke(
                {
                    "messages": [
                        HumanMessage(
                            content=user_message
                        )
                    ],
                    "submit_requested": False
                },
                config=config
            )

        print(
            "\nAgent:",
            result.get("reply", ""),
            "\n"
        )

        if result.get("status") == "confirmed":

            # New thread prevents old orders
            # from influencing new orders

            config["configurable"]["thread_id"] = (
                uuid4().hex
            )

    except Exception:

        print(
            "\nAgent: Something went wrong. "
            "Please check your configuration "
            "and try again.\n"
        )