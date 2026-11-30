from uuid import uuid4
from langgraph.types import Command
from workflow import graph

print("=" * 45)
print("WELCOME TO CLOTHING STORE AI AGENT")
print("=" * 45)

while True:

    message = input("\nYou: ").strip()

    # Exit
    if message.lower() == "exit":
        print("Agent: Thank you for visiting!")
        break

    # Handle empty messages
    if not message:
        continue

    # Handle greetings
    if message.lower() in [
        "hi", "hii", "hello", "hey",
        "good morning", "good evening"
    ]:
        print("Agent: Hello! Welcome to our clothing store.")
        print("Agent: How can I help you today?")
        continue

    # Handle thanks
    if message.lower() in [
        "thanks", "thank you"
    ]:
        print("Agent: You're welcome!")
        continue

    config = {
        "configurable": {
            "thread_id": str(uuid4())
        }
    }

    try:
        result = graph.invoke(
            {"message": message},
            config=config
        )

        approval = result["__interrupt__"][0].value

        print("\n----- ORDER DETAILS -----")

        for key, value in approval["order"].items():
            print(f"{key}: {value}")

        decision = input(
            "\nDo you approve this order? (yes/no): "
        ).strip().lower()

        while decision not in ["yes", "no"]:
            decision = input(
                "Please enter yes or no: "
            ).strip().lower()

        result = graph.invoke(
            Command(resume=decision),
            config=config
        )

        print("\nAgent:", result["response"])

    except Exception as error:
        print("Error:", type(error).__name__)
        print("Agent: Please provide your complete order details.")
        print("Include name, product, size, colour and quantity.")