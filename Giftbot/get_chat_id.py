import os
from dotenv import load_dotenv
from telegram.ext import Application, CommandHandler

load_dotenv()

async def chatid(update, context):
    await update.message.reply_text(
        f"Your Chat ID: {update.effective_chat.id}"
    )

app = Application.builder().token(
    os.environ["TELEGRAM_BOT_TOKEN"]
).build()

app.add_handler(CommandHandler("chatid", chatid))

print("Chat ID bot is running...")

app.run_polling()