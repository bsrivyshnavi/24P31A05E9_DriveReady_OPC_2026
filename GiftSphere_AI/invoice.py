"""Deterministic invoice math and retryable PDF rendering."""
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.sax.saxutils import escape

import config


def money(paise):
    return f"INR {Decimal(paise) / 100:,.2f}"


def calculate_invoice(products):
    lines = []
    for product in products:
        subtotal = product["quantity"] * product["selling_price_paise"]
        discount = product.get("discount_paise", 0)
        if not isinstance(discount, int) or not 0 <= discount <= subtotal:
            raise ValueError("Invalid line discount.")
        taxable = subtotal - discount
        tax = int((Decimal(taxable) * Decimal(product["tax_rate"]) / 100).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        ))
        lines.append({**product, "subtotal_paise": subtotal, "discount_paise": discount,
                      "tax_amount_paise": tax, "total_amount_paise": taxable + tax})
    totals = {key: sum(line[key] for line in lines) for key in
              ("subtotal_paise", "discount_paise", "tax_amount_paise", "total_amount_paise")}
    return {**totals, "items": lines}


def invoice_number(order_id, completed_at):
    return f"GS-{completed_at[:4]}-{order_id:06d}"


def invoice_pdf(invoice, items, address):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    path = config.INVOICES / f"{invoice['invoice_number']}.pdf"
    if path.is_file():
        return path
    styles = getSampleStyleSheet()

    def paragraph(text, style="BodyText"):
        return Paragraph(escape(str(text)), styles[style])

    table = [["Product", "Qty", "Unit price", "Discount", "Taxable", "Rate", "Tax", "Total"]]
    for item in items:
        taxable = item["quantity"] * item["selling_price_paise"] - item["discount_paise"]
        table.append([
            paragraph(item["product_name"]), str(item["quantity"]), money(item["selling_price_paise"]),
            money(item["discount_paise"]), money(taxable), f"{item['tax_rate']}%",
            money(item["tax_amount_paise"]), money(item["total_amount_paise"]),
        ])
    items_table = Table(table, colWidths=[136, 43, 90, 85, 102, 52, 93, 105], repeatRows=1)
    items_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#154854")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.whitesmoke, colors.white]),
    ]))
    story = [
        paragraph(config.APP_NAME, "Title"),
        paragraph(config.BUSINESS_NAME, "Heading2"),
        paragraph(config.BUSINESS_ADDRESS),
        paragraph(config.BUSINESS_CONTACT),
        paragraph(f"Invoice {invoice['invoice_number']}", "Heading2"),
        paragraph(f"{invoice['invoice_date'][:10]} | Order #{invoice['order_id']}"),
        paragraph(f"Customer: {invoice['customer_name']}"),
        paragraph(f"Delivery: {address}"),
        Spacer(1, 10), items_table, Spacer(1, 10),
        paragraph(f"Subtotal: {money(invoice['subtotal_paise'])}"),
        paragraph(f"Discount: {money(invoice['discount_paise'])}"),
        paragraph(f"Illustrative tax: {money(invoice['tax_amount_paise'])}"),
        paragraph(f"Final payable amount: {money(invoice['total_amount_paise'])}", "Heading2"),
        paragraph(f"Payment: {invoice['payment_status']} ({invoice['payment_method']}, simulated)"),
        paragraph("Prototype invoice with illustrative tax."),
    ]
    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as temp:
        temporary = Path(temp.name)
    try:
        SimpleDocTemplate(str(temporary), pagesize=landscape(A4), leftMargin=32, rightMargin=32).build(story)
        try:
            temporary.replace(path)
        except PermissionError:
            if not path.is_file():
                raise
    finally:
        temporary.unlink(missing_ok=True)
    return path
