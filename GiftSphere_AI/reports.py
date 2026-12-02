"""Excel accounting exports."""
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import accounting
import config
from database import BusinessError

AMOUNTS = ("taxable_sales_paise", "discount_paise", "tax_amount_paise", "invoice_total_paise",
           "cost_of_goods_sold_paise", "gross_profit_paise")
DATES = ("start", "end", "sale_date", "verified_at")
PROFIT = ("start", "end", "taxable_sales_paise", "cost_of_goods_sold_paise",
          "gross_profit_paise", "gross_profit_margin")


def prepare(row, columns):
    values = []
    for field in columns:
        value = row.get(field)
        if field.endswith("_paise") and value is not None:
            value = Decimal(value) / 100
        elif field in DATES and value:
            value = datetime.fromisoformat(value).replace(tzinfo=None)
        elif field in ("gross_profit_margin", "tax_rate") and value is not None:
            value = Decimal(value) / 100
        elif isinstance(value, str):
            # Excel text beginning with these characters can be interpreted as a formula.
            value = "".join(char for char in value if char in "\t\n\r" or ord(char) >= 32)
            if value.lstrip().startswith(("=", "+", "-", "@")):
                value = "'" + value
        values.append(value)
    return values


def heading(field):
    names = {"taxable_sales_paise": "Revenue / Taxable Sales (INR)",
             "sale_date": "Invoice Date (IST)", "verified_at": "Verified At (IST)"}
    if field in names:
        return names[field]
    label = field.removesuffix("_paise").replace("_", " ").title()
    return f"{label} (INR)" if field.endswith("_paise") else label


def write_sheet(writer, name, rows, columns):
    frame = pd.DataFrame([prepare(row, columns) for row in rows], columns=[heading(field) for field in columns])
    # Pandas emits Decimal values as text. Excel amounts need numeric cells.
    for index, field in enumerate(columns):
        if field.endswith("_paise") or field in ("gross_profit_margin", "tax_rate"):
            label = frame.columns[index]
            frame[label] = pd.to_numeric(frame[label])
    frame.to_excel(writer, sheet_name=name, index=False)
    sheet = writer.sheets[name]
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    sheet.row_dimensions[1].height = 25
    for index, field in enumerate(columns, 1):
        cells = sheet[get_column_letter(index)]
        cells[0].fill = PatternFill("solid", fgColor="154854")
        cells[0].font = Font(color="FFFFFF", bold=True)
        cells[0].alignment = Alignment(vertical="center")
        width = max(len(str(cell.value or "")) for cell in cells) + 3
        sheet.column_dimensions[cells[0].column_letter].width = min(48, max(14, width))
        for cell in cells[1:]:
            if field.endswith("_paise"):
                cell.number_format = '"INR " #,##0.00;[Red]-"INR " #,##0.00'
            elif field in DATES:
                cell.number_format = "yyyy-mm-dd" if field in ("start", "end") else "yyyy-mm-dd hh:mm"
            elif field in ("gross_profit_margin", "tax_rate"):
                cell.number_format = "0.00%"


def generate_accounting_report(period="month", start=None, end=None):
    first, last, sales, lines, payments, inventory = accounting.snapshot(period, start, end)
    if period == "all":
        first = sales[0]["sale_date"][:10] if sales else None
        last = config.now().date().isoformat()
        filename_period = "all-time"
    else:
        filename_period = f"{first}-{last}"
    summary = {"start": first, "end": last, **accounting.summarize(sales)}
    for product in inventory:
        product["stock_status"] = (
            "Inactive" if not product["active"] else
            "Low" if product["stock_quantity"] <= int(config.LOW_STOCK_THRESHOLD) else "Available"
        )
    sheets = [
        ("Sales Summary", [summary], ("start", "end", "completed_sales", *AMOUNTS)),
        ("Customer Purchase Records", sales, ("order_id", "customer", "sale_date", "invoice_number",
                                              "payment_method", "taxable_sales_paise", "tax_amount_paise",
                                              "invoice_total_paise")),
        ("Invoice Records", sales, ("invoice_number", "order_id", "customer", "sale_date",
                                   "taxable_sales_paise", "tax_amount_paise", "invoice_total_paise", "payment_status")),
        ("Product-wise Sales", accounting.product_sales(lines),
         ("product_id", "product_name", "quantity", "taxable_sales_paise",
          "cost_of_goods_sold_paise", "gross_profit_paise")),
        ("Tax Summary", accounting.tax_summary(lines),
         ("invoice_number", "taxable_sales_paise", "tax_rate", "tax_amount_paise")),
        ("Payment Records", payments, ("order_id", "payment_method", "payment_amount_paise",
                                       "payment_status", "verified_at", "order_status")),
        ("Inventory", inventory, ("product_id", "product_name", "stock_quantity",
                                  "selling_price_paise", "purchase_cost_paise", "stock_status")),
        ("Gross Profit", [summary], PROFIT),
    ]
    name = f"accounting-{filename_period}-{uuid4().hex}.xlsx"
    path = config.REPORTS / name
    temporary = path.with_suffix(".tmp.xlsx")
    try:
        with pd.ExcelWriter(temporary, engine="openpyxl") as writer:
            for sheet, rows, columns in sheets:
                write_sheet(writer, sheet, rows, columns)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return name


def generate_daily_report():
    return generate_accounting_report("day")


def generate_weekly_report():
    return generate_accounting_report("week")


def generate_monthly_report():
    return generate_accounting_report("month")


def generate_custom_date_report(start, end):
    return generate_accounting_report("custom", start, end)


def generate_inventory_report():
    return generate_accounting_report("all")


def download_report(name):
    config.require_owner()
    if Path(name).name != name or not name.startswith("accounting-") or not name.endswith(".xlsx"):
        raise BusinessError("Report not found.")
    return (config.REPORTS / name).read_bytes()
