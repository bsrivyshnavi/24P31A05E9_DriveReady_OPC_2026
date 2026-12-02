from uuid import uuid4
from langgraph.types import Command
from langgraph.errors import GraphRecursionError

from workflow import graph


def show_menu():

    print("\n----- CLOTHING MENU -----")
    print("1. Black Shirt (M)   - Rs.799")
    print("2. White Shirt (L)   - Rs.799")
    print("3. Black T-shirt (M) - Rs.499")
    print("4. Blue Jeans (L)    - Rs.1299")
    print("5. Grey Hoodie (XL)  - Rs.1499")

    print("\nPlease enter your order details.")
    print("Include name, product, size, colour and quantity.")


print("=" * 45)
print("WELCOME TO CLOTHING STORE AI")
print("=" * 45)


while True:

    message = input("\nCustomer: ").strip()

    if not message:
        continue

    if message.lower() == "exit":

        print("Agent: Thank you for visiting!")
        break

    if message.lower() in [
        "hi", "hii", "hello", "hey",
        "menu", "show menu"
    ]:

        print("Agent: Welcome to our clothing store!")
        show_menu()
        continue

    if message.lower() in ["thanks", "thank you"]:

        print("Agent: You're welcome!")
        continue

    config = {
        "configurable": {
            "thread_id": str(uuid4())
        },
        "recursion_limit": 25
    }

    try:

        result = graph.invoke(
            {
                "message": message,
                "customer_done": False,
                "inventory_done": False,
                "order_done": False,
                "available": False,
                "saved": False
            },
            config=config
        )

        # Check for human approval
        if result.get("__interrupt__"):

            approval = result["__interrupt__"][0].value

            print("\n----- ORDER DETAILS -----")

            for key, value in approval["order"].items():

                print(f"{key}: {value}")

            print(
                "Total price: Rs.",
                approval["total_price"]
            )

            decision = input(
                "\nOwner approval (yes/no): "
            ).strip().lower()

            while decision not in ["yes", "no"]:

                decision = input(
                    "Enter yes or no: "
                ).strip().lower()

            result = graph.invoke(
                Command(resume=decision),
                config=config
            )

        print(
            "\nAgent:",
            result.get("response", "Process completed.")
        )

    except GraphRecursionError:

        print("ERROR: Supervisor recursion limit reached.")
        print("Check team.log for repeated agent calls.")

    except Exception as error:

        print("Error:", type(error).__name__)
        print(str(error))
        print("Please check your input and configuration.")