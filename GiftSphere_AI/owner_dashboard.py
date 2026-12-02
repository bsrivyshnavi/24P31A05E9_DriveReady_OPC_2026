"""Streamlit views for the private owner workspace."""
from collections import defaultdict
from datetime import date, datetime, timedelta

import plotly.graph_objects as go
import streamlit as st

import accounting
import config
import database
import reports
import tools
from invoice import money

SECTIONS = ("Overview", "Orders", "Payments", "Inventory", "Sales Analytics", "Invoices",
            "Reports", "AI Business Assistant")
PERIODS = {"Today": "day", "This Week": "week", "This Month": "month", "Custom Date Range": "custom"}
PAYMENT_METHODS = ("UPI", "Cash", "Card", "Bank Transfer")
TEAL = "#087f77"
EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def period_filter(key, default=0):
    label = st.selectbox("Date range", tuple(PERIODS), index=default, key=f"{key}-period")
    period = PERIODS[label]
    if period != "custom":
        return {"period": period}
    today = config.now().date()
    selected = st.date_input("Start and end dates", (today.replace(day=1), today), key=f"{key}-dates")
    if len(selected) != 2:
        st.info("Choose both a start and an end date.")
        return None
    start, end = selected
    return {"period": period, "start": start.isoformat(), "end": end.isoformat()}


def sales_dashboard(*, charts):
    period = period_filter("analytics" if charts else "overview")
    if period is None:
        return
    start, end, sales, lines, payments, inventory = accounting.snapshot(**period)
    totals = accounting.period_totals(sales, lines, payments, start, end)
    statuses = accounting.get_order_status_counts(start, end)
    low_stock = sum(bool(product["active"]) and product["stock_quantity"] <= int(config.LOW_STOCK_THRESHOLD)
                    for product in inventory)
    st.caption(f"{start} to {end} · Asia/Kolkata")
    metrics = (
        ("Sales revenue", money(totals["taxable_sales_paise"])),
        ("Completed orders", totals["completed_sales"]),
        ("Total units sold", totals["total_units_sold"]),
        ("Gross profit", money(totals["gross_profit_paise"])),
        ("Payments collected", money(totals["payments_collected_paise"])),
        ("Tax collected", money(totals["tax_amount_paise"])),
        ("Pending orders", statuses.get("pending", 0)),
        ("Low-stock products", low_stock),
    )
    for offset in (0, 4):
        for column, (label, value) in zip(st.columns(4), metrics[offset:offset + 4]):
            column.metric(label, value)
    if not sales:
        st.info("No completed sales in this date range.")
    if charts:
        st.caption("Payments follow verification dates. Order status follows order creation dates. Low stock reflects current inventory.")
        sales_charts(start, end, sales, lines, totals, statuses)


def plot(figure, title, *, currency=False):
    figure.update_layout(title=title, height=320, margin=dict(l=20, r=20, t=55, b=20),
                         colorway=[TEAL, "#45a69b", "#42697b", "#a0b6bf", "#d6e3dc"])
    if currency:
        figure.update_yaxes(tickprefix="₹", tickformat=",.0f")
    st.plotly_chart(figure, width="stretch", config={"displaylogo": False})


def trend_points(start, end, sales):
    daily = start == end
    totals = defaultdict(int)
    for sale in sales:
        stamp = datetime.fromisoformat(sale["sale_date"]).astimezone(config.TIMEZONE)
        key = stamp.strftime("%H:00") if daily else stamp.date().isoformat()
        totals[key] += sale["taxable_sales_paise"]
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if daily:
        keys = [f"{hour:02d}:00" for hour in range(24)]
    elif (last - first).days <= 366:
        keys = [(first + timedelta(days=offset)).isoformat() for offset in range((last - first).days + 1)]
    else:
        keys = sorted(totals)
    return keys, [totals[key] / 100 for key in keys]


def sales_charts(start, end, sales, lines, totals, statuses):
    dates, revenue = trend_points(start, end, sales)
    plot(go.Figure(go.Scatter(x=dates, y=revenue, mode="lines+markers", line_color=TEAL,
                              hovertemplate="%{x}<br>₹%{y:,.2f}<extra></extra>")),
         "Sales revenue trend", currency=True)
    left, right = st.columns(2)
    with left:
        plot(go.Figure(go.Bar(
            x=["Revenue", "Product costs", "Gross profit"],
            y=[totals[field] / 100 for field in ("taxable_sales_paise", "cost_of_goods_sold_paise",
                                               "gross_profit_paise")],
            marker_color=[TEAL, "#85a4a2", "#427387"],
            hovertemplate="%{x}<br>₹%{y:,.2f}<extra></extra>",
        )), "Revenue, costs and gross profit", currency=True)
    with right:
        breakdown = {row["method"]: row["amount_paise"] for row in totals["payment_methods"]}
        st.markdown("**Verified payments by method**")
        if not sum(breakdown.values()):
            st.caption("No verified payment collections in this date range.")
        else:
            plot(go.Figure(go.Pie(labels=list(PAYMENT_METHODS),
                                  values=[breakdown.get(method, 0) / 100 for method in PAYMENT_METHODS],
                                  hole=.58, sort=False, textinfo="percent",
                                  hovertemplate="%{label}<br>₹%{value:,.2f}<extra></extra>")), None)
    left, right = st.columns(2)
    with left:
        products = list(reversed(accounting.product_sales(lines)[:10]))
        if not products:
            st.markdown("**Best-selling products**")
            st.caption("No units sold in this date range.")
        else:
            plot(go.Figure(go.Bar(x=[row["quantity"] for row in products],
                                  y=[row["product_name"] for row in products], orientation="h",
                                  marker_color=TEAL, hovertemplate="%{y}<br>%{x} units<extra></extra>")),
                 "Best-selling products")
    with right:
        labels = ("pending", "approved", "rejected", "completed", "cancelled")
        plot(go.Figure(go.Bar(x=[label.title() for label in labels],
                              y=[statuses.get(label, 0) for label in labels],
                              marker_color=TEAL, hovertemplate="%{x}<br>%{y} orders<extra></extra>")),
             "Order status")


def apply_action(action, order_id, method=None):
    try:
        proposal = tools.propose_order(action, order_id, method)
        tools.apply_proposal(proposal, "", confirmed=True)
    except database.BusinessError as error:
        st.session_state.owner_feedback = ("warning", str(error))
    else:
        message = {"approve": "approved", "reject": "rejected", "verify": "paid and completed",
                   "complete": "completed"}[action]
        st.session_state.owner_feedback = ("success", f"Order #{order_id} {message}.")
    st.rerun()


def order_view():
    statuses = ("All", "Pending", "Approved", "Rejected", "Completed", "Cancelled")
    status = st.selectbox("Order status", statuses, index=1)
    orders = database.list_orders(status=None if status == "All" else status.lower())
    if not orders:
        st.info("No orders match this status.")
    for order in orders:
        order_id = order["order_id"]
        with st.expander(f"Order #{order_id} · {order['order_status'].title()} · {money(order['total_amount_paise'])}"):
            st.write(order["customer"]["customer_name"])
            st.text(order["customer"]["delivery_address"])
            st.text(order["customer"]["phone_number"])
            for item in order["items"]:
                st.text(f"{item['quantity']} × {item['product_name']} · {money(item['total_amount_paise'])}")
            st.caption(f"Illustrative tax {money(order['tax_amount_paise'])} · Payment {order['payment_status']}")
            if order["order_status"] == "pending":
                with st.form(f"review-order-{order_id}"):
                    decision = st.radio("Owner decision", ("Approve", "Reject"), horizontal=True)
                    if st.form_submit_button("Confirm decision"):
                        apply_action(decision.lower(), order_id)
            if order["order_status"] == "approved" and order["payment_status"] == "verified":
                if st.button("Retry sale completion", key=f"retry-sale-{order_id}"):
                    apply_action("complete", order_id)


def payment_view():
    st.subheader("Simulated payment verification")
    queue = tools.get_payments_for_verification()
    if queue:
        options = {row["order_id"]: row for row in queue}
        with st.form("simulate-payment"):
            order_id = st.selectbox("Approved order", tuple(options),
                                    format_func=lambda key: f"Order #{key} · {money(options[key]['total_amount_paise'])}")
            method = st.selectbox("Simulated payment method", PAYMENT_METHODS)
            if st.form_submit_button("Confirm simulated payment", type="primary"):
                apply_action("verify", order_id, method)
    else:
        st.caption("No approved orders are awaiting payment.")
    st.subheader("Payment records")
    period = period_filter("payments", default=2)
    if period is None:
        return
    left, right = st.columns(2)
    method = left.selectbox("Payment method", ("All methods", *PAYMENT_METHODS))
    status = right.selectbox("Payment status", ("All statuses", "Verified", "Unpaid"))
    data = []
    for row in accounting.get_payment_summary(**period):
        row_method = row["payment_method"]
        if method != "All methods" and method.casefold() != (row_method or "").casefold():
            continue
        if status != "All statuses" and status.lower() != row["payment_status"]:
            continue
        data.append({"Payment ID": row["payment_id"], "Order ID": row["order_id"],
                     "Amount": money(row["payment_amount_paise"] if row["payment_id"] else row["total_amount_paise"]),
                     "Method": "Bank Transfer" if (row_method or "").casefold() == "bank transfer" else row_method,
                     "Status": row["payment_status"].title(), "Order status": row["order_status"].title(),
                     "Transaction date (IST)": row["created_at"], "Verified at (IST)": row["verified_at"],
                     "Reference": row["transaction_reference"]})
    if data:
        st.dataframe(data, hide_index=True, width="stretch")
    else:
        st.info("No payment records match these filters.")


def inventory_view():
    query = st.text_input("Search inventory")
    low_only = st.checkbox("Low stock only")
    products = tools.get_low_stock_products() if low_only else tools.get_inventory_status(query)
    if low_only and query:
        products = [row for row in products if tools.matches(query, tools.searchable(row))]
    if not products:
        st.info("No products match these filters.")
        return
    st.dataframe([{"Product ID": row["product_id"], "Product": row["product_name"],
                   "Category": row["category"], "In stock": row["stock_quantity"],
                   "Selling price": money(row["selling_price_paise"]),
                   "Unit cost": money(row["purchase_cost_paise"]), "Active": bool(row["active"])}
                  for row in products], hide_index=True, width="stretch")


def invoices_view():
    invoices = tools.get_all_invoices()
    if not invoices:
        st.info("Completed sales will appear here with their invoices.")
        return
    by_order = {row["order_id"]: row for row in invoices}
    order_id = st.selectbox("Invoice", tuple(by_order),
                            format_func=lambda key: f"{by_order[key]['invoice_number']} · Order #{key}")
    row = by_order[order_id]
    st.caption(f"{row['invoice_date'][:10]} · {money(row['total_amount_paise'])}")
    path = tools.get_owner_invoice(order_id)
    st.download_button("Download PDF invoice", path.read_bytes(), path.name, "application/pdf", on_click="ignore")


def reports_view():
    period = period_filter("reports", default=2)
    if period is None:
        return
    if st.button("Generate Excel report", type="primary"):
        st.session_state.report_export = (period, reports.generate_accounting_report(**period))
    export = st.session_state.get("report_export")
    if export and export[0] == period:
        name = export[1]
        st.download_button("Download Excel report", reports.download_report(name), name, EXCEL, on_click="ignore")


def render(section):
    config.require_owner()
    feedback = st.session_state.pop("owner_feedback", None)
    if feedback:
        level, message = feedback
        (st.success if level == "success" else st.warning)(message)
    views = {"Overview": lambda: sales_dashboard(charts=False),
             "Sales Analytics": lambda: sales_dashboard(charts=True), "Orders": order_view,
             "Payments": payment_view, "Inventory": inventory_view, "Invoices": invoices_view,
             "Reports": reports_view}
    if section in views:
        views[section]()
