
import os
import json
import smtplib
import gspread

from datetime import datetime
from dotenv import load_dotenv
from email.message import EmailMessage
from google.oauth2.service_account import Credentials

load_dotenv()

# FORMAT ORDER DETAILS

def format_order(order):

    items = "\n".join(
        f"- {item['product']} x {item['quantity']}"
        f"\n  Customization: "
        f"{item.get('customization', 'None')}"
        for item in order.get("items", [])
    )

    return (
        f"Order ID: {order.get('order_id', '')}\n"
        f"Customer: {order.get('customer_name', '')}\n"
        f"Occasion: {order.get('occasion', '')}\n"
        f"Items:\n{items}\n"
        f"Gift Box: "
        f"{order.get('box_customization', '')}"
    )

# GOOGLE SHEETS CONNECTION

def get_sheet():

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets"
    ]

    credentials = Credentials.from_service_account_file(
        os.getenv(
            "GOOGLE_CREDENTIALS",
            "credentials.json"
        ),
        scopes=scopes
    )

    client = gspread.authorize(credentials)

    sheet = client.open_by_key(
        os.environ["GOOGLE_SHEET_ID"]
    ).sheet1

    return sheet

# SAVE APPROVED ORDER

def save_order(order):

    sheet = get_sheet()

    headers = [
        "Order ID",
        "Customer Name",
        "Occasion",
        "Items",
        "Box Customization",
        "Status",
        "Date"
    ]

    if not sheet.row_values(1):

        sheet.append_row(
            headers,
            value_input_option="RAW"
        )

    if sheet.row_values(1) != headers:

        raise ValueError(
            "Google Sheet headers do not "
            "match the required order columns."
        )

    # PREVENT DUPLICATE ORDERS

    if order["order_id"] in sheet.col_values(1):

        print("Order already saved")
        return

    sheet.append_row([
        order["order_id"],
        order["customer_name"],
        order.get("occasion", ""),
        json.dumps(
            order["items"],
            ensure_ascii=False
        ),
        order.get("box_customization", ""),
        "Approved",
        datetime.now().strftime(
            "%d-%m-%Y %H:%M"
        )
    ], value_input_option="RAW")

    print("Order saved in Google Sheets")

# GMAIL NOTIFICATION

def send_email(order):

    email = os.environ["EMAIL_ADDRESS"]

    password = os.environ[
        "EMAIL_PASSWORD"
    ].replace(" ", "")

    admin_email = os.environ["ADMIN_EMAIL"]

    message = EmailMessage()

    message["From"] = email
    message["To"] = admin_email

    message["Subject"] = (
        f"GiftSphere Order Confirmed - "
        f"{order['order_id']}"
    )

    message.set_content(
        "A new GiftSphere order has been approved."
        "\n\n"
        + format_order(order)
        + "\n\nThank you,\nGiftSphere AI"
    )

    with smtplib.SMTP_SSL(
        "smtp.gmail.com",
        465,
        timeout=20
    ) as server:

        server.login(email, password)
        server.send_message(message)

    print("Email notification sent")