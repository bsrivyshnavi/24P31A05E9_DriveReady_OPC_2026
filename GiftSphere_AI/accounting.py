"""Sales calculations and owner-only queries."""
from datetime import date, timedelta
from decimal import Decimal

import config
import database
from database import BusinessError
from models import SalesRecord


def make_sales_record(order, items, invoice_id):
    taxable = order["subtotal_paise"] - order["discount_paise"]
    cost = sum(item["quantity"] * item["purchase_cost_paise"] for item in items)
    return SalesRecord(
        order_id=order["order_id"], invoice_id=invoice_id, taxable_sales_paise=taxable,
        tax_amount_paise=order["tax_amount_paise"], invoice_total_paise=order["total_amount_paise"],
        cost_of_goods_sold_paise=cost, gross_profit_paise=taxable - cost,
    )


def period_range(period="month", start=None, end=None):
    today = config.now().date()
    if period == "day":
        return today.isoformat(), today.isoformat()
    if period == "week":
        monday = today - timedelta(days=today.weekday())
        return monday.isoformat(), today.isoformat()
    if period == "month":
        return today.replace(day=1).isoformat(), today.isoformat()
    if period == "all":
        return "0001-01-01", "9999-12-31"
    if period == "custom":
        try:
            first, last = date.fromisoformat(start), date.fromisoformat(end)
        except (TypeError, ValueError):
            raise BusinessError("Enter a start and end date in YYYY-MM-DD format.") from None
        if first > last:
            raise BusinessError("The start date must precede or equal the end date.")
        return first.isoformat(), last.isoformat()
    raise BusinessError("Choose day, week, month or a custom date range.")


SALES_SQL = """
    SELECT s.*, i.invoice_number, i.discount_paise, o.subtotal_paise,
           c.customer_name AS customer, p.payment_method, o.payment_status
    FROM sales_records s
    JOIN invoices i ON i.invoice_id=s.invoice_id
    JOIN orders o ON o.order_id=s.order_id
    JOIN customers c ON c.customer_id=s.customer_id
    JOIN payments p ON p.order_id=s.order_id
    WHERE o.order_status = 'completed' AND s.sale_date BETWEEN ? AND ?
    ORDER BY s.sale_date, s.sale_id
"""
LINES_SQL = """
    SELECT l.*, i.invoice_number, s.sale_date FROM order_items l
    JOIN sales_records s ON s.order_id=l.order_id
    JOIN invoices i ON i.invoice_id=s.invoice_id
    JOIN orders o ON o.order_id=s.order_id
    WHERE o.order_status = 'completed' AND s.sale_date BETWEEN ? AND ?
    ORDER BY s.sale_date, s.sale_id, l.order_item_id
"""


def sales_bounds(start, end):
    return start + "T00:00:00", end + "T23:59:59\uffff"


def snapshot(period="month", start=None, end=None):
    config.require_owner()
    start, end = period_range(period, start, end)
    bounds = sales_bounds(start, end)
    with database.connection() as db:
        db.execute("BEGIN")
        sales = database.rows(db, SALES_SQL, bounds)
        lines = database.rows(db, LINES_SQL, bounds)
        payments = database.rows(db, """
            SELECT o.order_id, c.customer_name AS customer, o.order_status, o.total_amount_paise,
                   o.created_at AS order_date, COALESCE(p.payment_status, o.payment_status) AS payment_status,
                   p.payment_id, p.payment_method, p.payment_amount_paise, p.created_at, p.verified_at,
                   p.transaction_reference
            FROM orders o JOIN customers c ON c.customer_id=o.customer_id
            LEFT JOIN payments p ON p.order_id=o.order_id
            WHERE (p.payment_id IS NULL AND substr(o.created_at,1,10) BETWEEN ? AND ?)
               OR substr(p.created_at,1,10) BETWEEN ? AND ?
               OR substr(p.verified_at,1,10) BETWEEN ? AND ?
            ORDER BY o.order_id
        """, (start, end, start, end, start, end))
        inventory = database.rows(db, """SELECT product_id, product_name, category, stock_quantity, active,
                                               selling_price_paise, purchase_cost_paise
                                        FROM products ORDER BY product_name""")
    return start, end, sales, lines, payments, inventory


def summarize(sales):
    fields = ("taxable_sales_paise", "discount_paise", "tax_amount_paise", "invoice_total_paise",
              "cost_of_goods_sold_paise", "gross_profit_paise")
    totals = {field: sum(row[field] for row in sales) for field in fields}
    revenue = totals["taxable_sales_paise"]
    margin = Decimal(totals["gross_profit_paise"]) * 100 / revenue if revenue else Decimal(0)
    return {"completed_sales": len(sales), **totals, "gross_profit_margin": round(margin, 2)}


def get_sales_by_date_range(start, end):
    return snapshot("custom", start, end)[2]


def get_daily_sales():
    return snapshot("day")[2]


def get_weekly_sales():
    return snapshot("week")[2]


def get_monthly_sales():
    return snapshot("month")[2]


def get_accounting_summary(period="month", start=None, end=None):
    first, last, sales, lines, payments, _ = snapshot(period, start, end)
    return {"start": first, "end": last, **period_totals(sales, lines, payments, first, last)}


def period_totals(sales, lines, payments, start, end):
    breakdown = payment_breakdown(payments, start, end)
    pending = [row for row in payments if row["payment_status"] == "unpaid"
               and row["order_status"] in ("pending", "approved")]
    return {**summarize(sales), "total_units_sold": sum(line["quantity"] for line in lines),
            "payments_collected_paise": sum(row["amount_paise"] for row in breakdown),
            "pending_payments_paise": sum(row["total_amount_paise"] for row in pending),
            "pending_payment_count": len(pending), "payment_methods": breakdown}


def get_total_revenue(**period):
    return get_accounting_summary(**period)["taxable_sales_paise"]


def get_total_tax(**period):
    return get_accounting_summary(**period)["tax_amount_paise"]


def get_cost_of_goods_sold(**period):
    return get_accounting_summary(**period)["cost_of_goods_sold_paise"]


def get_gross_profit(**period):
    return get_accounting_summary(**period)["gross_profit_paise"]


def get_pending_payments():
    config.require_owner()
    with database.connection() as db:
        return database.rows(db, """SELECT order_id, order_status, total_amount_paise FROM orders
                                    WHERE order_status IN ('pending','approved') AND payment_status='unpaid'
                                    ORDER BY order_id""")


def product_sales(lines):
    totals = {}
    for line in lines:
        key = line["product_id"]
        product = totals.setdefault(key, {
            "product_id": key, "product_name": line["product_name"], "quantity": 0,
            "taxable_sales_paise": 0, "cost_of_goods_sold_paise": 0, "gross_profit_paise": 0,
        })
        taxable = line["total_amount_paise"] - line["tax_amount_paise"]
        cost = line["quantity"] * line["purchase_cost_paise"]
        product["product_name"] = line["product_name"]
        product["quantity"] += line["quantity"]
        product["taxable_sales_paise"] += taxable
        product["cost_of_goods_sold_paise"] += cost
        product["gross_profit_paise"] += taxable - cost
    return sorted(totals.values(), key=lambda row: (-row["quantity"], row["product_id"]))


def get_product_wise_sales(period="month", start=None, end=None):
    return product_sales(snapshot(period, start, end)[3])


def customer_sales(sales):
    groups = {}
    for sale in sales:
        groups.setdefault((sale["customer_id"], sale["customer"]), []).append(sale)
    return [
        {"customer_id": customer_id, "customer": name, **summarize(records)}
        for (customer_id, name), records in groups.items()
    ]


def get_customer_wise_sales(period="all", start=None, end=None):
    return customer_sales(snapshot(period, start, end)[2])


def tax_summary(lines):
    totals = {}
    for line in lines:
        invoice, rate = line["invoice_number"], Decimal(line["tax_rate"])
        row = totals.setdefault((invoice, rate), {
            "invoice_number": invoice, "tax_rate": rate, "taxable_sales_paise": 0, "tax_amount_paise": 0,
        })
        row["taxable_sales_paise"] += line["total_amount_paise"] - line["tax_amount_paise"]
        row["tax_amount_paise"] += line["tax_amount_paise"]
    return list(totals.values())


def get_tax_summary(period="month", start=None, end=None):
    return tax_summary(snapshot(period, start, end)[3])


def get_payment_summary(period="month", start=None, end=None):
    return snapshot(period, start, end)[4]


def payment_breakdown(rows, start, end):
    methods = {}
    for row in rows:
        if row["payment_status"] != "verified" or not row["verified_at"]:
            continue
        if start <= row["verified_at"][:10] <= end:
            method = row["payment_method"]
            if method.casefold() == "bank transfer":
                method = "Bank Transfer"
            item = methods.setdefault(method, {"method": method, "amount_paise": 0, "count": 0})
            item["amount_paise"] += row["payment_amount_paise"]
            item["count"] += 1
    return sorted(methods.values(), key=lambda item: item["method"])


def get_payment_method_breakdown(period="month", start=None, end=None):
    first, last, _, _, payments, _ = snapshot(period, start, end)
    return payment_breakdown(payments, first, last)


def get_completed_order_count(**period):
    return get_accounting_summary(**period)["completed_sales"]


def get_total_units_sold(**period):
    return get_accounting_summary(**period)["total_units_sold"]


calculate_revenue = get_total_revenue
calculate_gross_profit = get_gross_profit
calculate_cost_of_goods_sold = get_cost_of_goods_sold
calculate_tax_collected = get_total_tax
get_best_selling_products = get_product_wise_sales


def compare_sales_periods(first, second):
    """Compare two period argument dictionaries, in integer paise for monetary fields."""
    a, b = get_accounting_summary(**first), get_accounting_summary(**second)
    fields = ("completed_sales", "total_units_sold", "taxable_sales_paise", "gross_profit_paise",
              "tax_amount_paise", "payments_collected_paise")
    return {"first": a, "second": b, "change": {field: b[field] - a[field] for field in fields}}


def get_order_status_counts(start, end):
    config.require_owner()
    with database.connection() as db:
        counts = database.rows(db, """SELECT order_status, COUNT(*) AS count FROM orders
            WHERE substr(created_at,1,10) BETWEEN ? AND ? GROUP BY order_status""", (start, end))
    return {row["order_status"]: row["count"] for row in counts}
