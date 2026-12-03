
import os
import asyncio
import logging

from dotenv import load_dotenv

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup
)

from telegram.error import BadRequest

from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters
)

from langchain_core.messages import HumanMessage

from graph import graph
from tools import format_order

load_dotenv()


# CONFIGURATION

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]

OWNER_CHAT_ID = int(
    os.getenv("OWNER_CHAT_ID")
    or os.environ["TELEGRAM_CHAT_ID"]
)


# STORE PENDING ORDERS

pending_orders = {}


# CUSTOMER SESSION

def get_config(chat_id):

    return {
        "configurable": {
            "thread_id": str(chat_id)
        }
    }


# RUN LANGGRAPH

async def run_graph(chat_id, payload):

    return await asyncio.to_thread(
        graph.invoke,
        payload,
        get_config(chat_id)
    )


# SEND CUSTOMER RESPONSE

async def send_reply(message, text):

    text = text or "How can I help you?"

    for index in range(0, len(text), 4000):

        await message.reply_text(
            text[index:index + 4000]
        )


# SAFE TELEGRAM MESSAGE EDITING

async def safe_edit_message(
    query,
    text,
    reply_markup=None
):

    try:

        await query.edit_message_text(
            text=text,
            reply_markup=reply_markup
        )

    except BadRequest as error:

        # Ignore error when the text and
        # buttons are already identical

        if "message is not modified" in str(error).lower():

            print("Telegram message already updated")

        else:

            raise


# PROCESS CUSTOMER MESSAGE

async def process_message(update, text):

    chat_id = update.effective_chat.id

    try:

        state = graph.get_state(
            get_config(chat_id)
        ).values

        if state.get("status") == "storage_failed":

            await update.message.reply_text(
                "Your order was approved, but "
                "saving is temporarily unavailable. "
                "The owner can retry saving it."
            )

            return

        result = await run_graph(
            chat_id,
            {
                "action": "chat",
                "chat_id": chat_id,
                "messages": [
                    HumanMessage(content=text)
                ]
            }
        )

        await send_reply(
            update.message,
            result.get("reply")
        )

    except Exception as error:

        print(
            "AI response error:",
            type(error).__name__
        )

        logging.exception("AI response failed")

        await update.message.reply_text(
            "Sorry, I could not process your "
            "message. Please try again."
        )


# START COMMAND

async def start(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    await process_message(
        update,
        "Hello"
    )


# GET TELEGRAM CHAT ID

async def chatid(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    await update.message.reply_text(
        f"Your Chat ID: {update.effective_chat.id}"
    )


# HANDLE CUSTOMER MESSAGES

async def reply(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    await process_message(
        update,
        update.message.text
    )


# CONFIRM CUSTOMER ORDER

async def confirm(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    chat_id = update.effective_chat.id

    config = get_config(chat_id)

    try:

        old_state = graph.get_state(
            config
        ).values

        status = old_state.get("status")

        if status == "pending":

            await update.message.reply_text(
                "Your order is already waiting "
                "for owner approval."
            )

            return

        if status == "storage_failed":

            await update.message.reply_text(
                "Your order has already been approved. "
                "The owner needs to retry saving it."
            )

            return

        # SEND ORDER TO APPROVAL AGENT

        result = await run_graph(
            chat_id,
            {
                "action": "submit",
                "chat_id": chat_id
            }
        )

        if result.get("status") != "pending":

            await send_reply(
                update.message,
                result.get("reply")
            )

            return

        order_id = result["order_id"]

        # APPROVE AND REJECT BUTTONS

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "Approve",
                    callback_data=f"approve:{order_id}"
                ),

                InlineKeyboardButton(
                    "Reject",
                    callback_data=f"reject:{order_id}"
                )
            ]
        ])

        order_text = (
            "NEW GIFTSPHERE ORDER\n\n"
            + format_order(result)
        )

        # REGISTER PENDING ORDER

        pending_orders[order_id] = chat_id

        # SEND ORDER TO OWNER

        try:

            await context.bot.send_message(
                chat_id=OWNER_CHAT_ID,
                text=order_text[:4000],
                reply_markup=keyboard
            )

        except Exception:

            pending_orders.pop(
                order_id,
                None
            )

            graph.update_state(
                config,
                {
                    "status": "draft",
                    "order_id": "",
                    "approved": False
                }
            )

            raise

        # NOTIFY CUSTOMER

        await send_reply(
            update.message,
            result.get("reply")
        )

        print(
            f"Order {order_id} submitted for approval"
        )

    except Exception as error:

        print(
            "Order submission error:",
            type(error).__name__
        )

        logging.exception(
            "Order submission failed"
        )

        await update.message.reply_text(
            "Could not submit your order. "
            "Please try /confirm again."
        )


# OWNER APPROVAL CALLBACK

async def approval_callback(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query

    # VERIFY OWNER IDENTITY

    if (
        query.from_user.id != OWNER_CHAT_ID
        or update.effective_chat.id != OWNER_CHAT_ID
    ):

        await query.answer(
            "Only the owner can approve or reject orders.",
            show_alert=True
        )

        return

    action, order_id = query.data.split(":", 1)

    customer_chat_id = pending_orders.get(
        order_id
    )

    # CHECK WHETHER ORDER EXISTS

    if customer_chat_id is None:

        await query.answer(
            "This order is no longer pending.",
            show_alert=True
        )

        return

    config = get_config(
        customer_chat_id
    )

    state = graph.get_state(
        config
    ).values

    # VALIDATE ACTIVE ORDER

    if (
        state.get("order_id") != order_id
        or state.get("status") not in [
            "pending",
            "storage_failed"
        ]
    ):

        pending_orders.pop(
            order_id,
            None
        )

        await query.answer(
            "This order is no longer active.",
            show_alert=True
        )

        return

    # PREVENT REJECTION AFTER APPROVAL

    if (
        state.get("status") == "storage_failed"
        and action == "reject"
    ):

        await query.answer(
            "This order is already approved. "
            "Please retry saving it.",
            show_alert=True
        )

        return

    await query.answer(
        "Processing order..."
    )

    try:

        # PROCESS APPROVAL OR REJECTION

        result = await run_graph(
            customer_chat_id,
            {
                "action": action,
                "approved": action == "approve"
            }
        )

        status = result.get("status")

        # GOOGLE SHEETS STORAGE FAILED

        if status == "storage_failed":

            retry_keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "Retry saving order",
                        callback_data=f"approve:{order_id}"
                    )
                ]
            ])

            await safe_edit_message(
                query,
                text=(
                    f"Order {order_id} was approved, "
                    "but saving to Google Sheets failed."
                    "\n\nPlease retry after fixing "
                    "the Google Sheets connection."
                ),
                reply_markup=retry_keyboard
            )

            print(
                f"Google Sheets storage failed "
                f"for order {order_id}"
            )

        # ORDER CONFIRMED

        elif status == "confirmed":

            pending_orders.pop(
                order_id,
                None
            )

            await safe_edit_message(
                query,
                text=(
                    "ORDER CONFIRMED\n\n"
                    f"Order ID: {order_id}\n"
                    "Status: Approved and Saved"
                )
            )

            print(
                f"Order {order_id} confirmed successfully"
            )

        # ORDER REJECTED

        elif status == "rejected":

            pending_orders.pop(
                order_id,
                None
            )

            await safe_edit_message(
                query,
                text=(
                    "ORDER REJECTED\n\n"
                    f"Order ID: {order_id}\n"
                    "Status: Rejected"
                )
            )

            print(
                f"Order {order_id} rejected"
            )

        else:

            await context.bot.send_message(
                chat_id=OWNER_CHAT_ID,
                text=(
                    f"Order {order_id} returned "
                    f"unexpected status: {status}"
                )
            )

            return

        # SEND FINAL STATUS TO CUSTOMER

        customer_reply = result.get(
            "reply",
            "Your order status has been updated."
        )

        try:

            await context.bot.send_message(
                chat_id=customer_chat_id,
                text=customer_reply[:4000]
            )

        except Exception:

            logging.exception(
                "Customer notification failed"
            )

            await context.bot.send_message(
                chat_id=OWNER_CHAT_ID,
                text=(
                    "Order processed, but the "
                    "customer could not be notified."
                )
            )

    except BadRequest as error:

        print(
            "Telegram BadRequest:",
            str(error)
        )

        logging.exception(
            "Telegram approval update failed"
        )

    except Exception as error:

        print(
            "Approval error:",
            type(error).__name__
        )

        logging.exception(
            "Order approval failed"
        )

        await context.bot.send_message(
            chat_id=OWNER_CHAT_ID,
            text=(
                f"An error occurred while processing "
                f"order {order_id}.\n"
                "Check the VS Code terminal and team.log."
            )
        )


# GLOBAL ERROR HANDLER

async def error_handler(update, context):

    print(
        "Telegram error:",
        type(context.error).__name__
    )

    logging.error(
        "Telegram error: %s",
        type(context.error).__name__
    )


# MAIN APPLICATION

def main():

    app = Application.builder().token(
        BOT_TOKEN
    ).build()

    # START COMMAND

    app.add_handler(
        CommandHandler(
            "start",
            start,
            filters=filters.ChatType.PRIVATE
        )
    )

    # CHAT ID COMMANDS

    app.add_handler(
        CommandHandler(
            "chatid",
            chatid,
            filters=filters.ChatType.PRIVATE
        )
    )

    app.add_handler(
        CommandHandler(
            "myid",
            chatid,
            filters=filters.ChatType.PRIVATE
        )
    )

    # CONFIRM COMMAND

    app.add_handler(
        CommandHandler(
            "confirm",
            confirm,
            filters=filters.ChatType.PRIVATE
        )
    )

    # OWNER APPROVAL BUTTONS

    app.add_handler(
        CallbackQueryHandler(
            approval_callback,
            pattern=r"^(approve|reject):"
        )
    )

    # CUSTOMER TEXT MESSAGES

    app.add_handler(
        MessageHandler(
            filters.ChatType.PRIVATE
            & filters.TEXT
            & ~filters.COMMAND,
            reply
        )
    )

    # REGISTER ERROR HANDLER

    app.add_error_handler(
        error_handler
    )

    print("GiftSphere AI Bot is running...")

    app.run_polling(
        allowed_updates=Update.ALL_TYPES
    )


if __name__ == "__main__":

    main()
