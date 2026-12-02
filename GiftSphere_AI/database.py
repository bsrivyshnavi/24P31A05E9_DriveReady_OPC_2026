"""SQLite persistence and the order lifecycle."""
import csv
import sqlite3
from contextlib import contextmanager
from decimal import Decimal
from hashlib import sha256
from json import dumps
from uuid import uuid4

import config
from invoice import calculate_invoice, invoice_number
from models import OrderItem, Payment, Product


class BusinessError(ValueError):
    """An error whose message is suitable for the interface."""


@contextmanager
def connection(write=False):
    db = sqlite3.connect(config.DATABASE, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS setup (key TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS customers (
    customer_id INTEGER PRIMARY KEY, customer_name TEXT NOT NULL,
    phone_number TEXT NOT NULL, delivery_address TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS owner_actions (request_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY, product_name TEXT NOT NULL, category TEXT NOT NULL,
    description TEXT NOT NULL, occasion TEXT NOT NULL,
    selling_price_paise INTEGER NOT NULL CHECK(selling_price_paise >= 0),
    purchase_cost_paise INTEGER NOT NULL CHECK(purchase_cost_paise >= 0),
    stock_quantity INTEGER NOT NULL CHECK(stock_quantity >= 0),
    tax_rate TEXT NOT NULL, active INTEGER NOT NULL,
    recipients TEXT NOT NULL DEFAULT '', featured INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    order_id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers, session_id TEXT NOT NULL,
    subtotal_paise INTEGER NOT NULL, discount_paise INTEGER NOT NULL,
    tax_amount_paise INTEGER NOT NULL, total_amount_paise INTEGER NOT NULL,
    order_status TEXT NOT NULL CHECK(order_status IN ('pending','approved','rejected','cancelled','completed')),
    payment_status TEXT NOT NULL CHECK(payment_status IN ('unpaid','verified')),
    created_at TEXT NOT NULL, completed_at TEXT, updated_at TEXT NOT NULL,
    request_id TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS order_items (
    order_item_id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders,
    product_id TEXT NOT NULL REFERENCES products, product_name TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity > 0), selling_price_paise INTEGER NOT NULL,
    purchase_cost_paise INTEGER NOT NULL, discount_paise INTEGER NOT NULL,
    tax_rate TEXT NOT NULL, tax_amount_paise INTEGER NOT NULL, total_amount_paise INTEGER NOT NULL,
    UNIQUE(order_id, product_id)
);
CREATE TABLE IF NOT EXISTS payments (
    payment_id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL UNIQUE REFERENCES orders,
    payment_method TEXT NOT NULL, payment_amount_paise INTEGER NOT NULL,
    payment_status TEXT NOT NULL,
    verified_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS invoices (
    invoice_id INTEGER PRIMARY KEY, invoice_number TEXT NOT NULL UNIQUE,
    order_id INTEGER NOT NULL UNIQUE REFERENCES orders, customer_id INTEGER NOT NULL REFERENCES customers,
    invoice_date TEXT NOT NULL, subtotal_paise INTEGER NOT NULL, discount_paise INTEGER NOT NULL,
    tax_amount_paise INTEGER NOT NULL, total_amount_paise INTEGER NOT NULL, pdf_path TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sales_records (
    sale_id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL UNIQUE REFERENCES orders,
    invoice_id INTEGER NOT NULL UNIQUE REFERENCES invoices, customer_id INTEGER NOT NULL REFERENCES customers,
    taxable_sales_paise INTEGER NOT NULL, tax_amount_paise INTEGER NOT NULL,
    invoice_total_paise INTEGER NOT NULL, cost_of_goods_sold_paise INTEGER NOT NULL,
    gross_profit_paise INTEGER NOT NULL, sale_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory_transactions (
    transaction_id INTEGER PRIMARY KEY, product_id TEXT NOT NULL REFERENCES products,
    order_id INTEGER REFERENCES orders, quantity_change INTEGER NOT NULL,
    transaction_type TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS order_workflows (
    order_id INTEGER PRIMARY KEY REFERENCES orders,
    thread_id TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS order_status_history (
    history_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders,
    order_status TEXT NOT NULL,
    payment_status TEXT NOT NULL,
    changed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS order_history_order ON order_status_history(order_id, history_id);
CREATE INDEX IF NOT EXISTS orders_customer ON orders(session_id, order_id);
CREATE INDEX IF NOT EXISTS sales_date ON sales_records(sale_date);
"""
PRODUCT_FIELDS = tuple(Product.model_fields)
PUBLIC_PRODUCT = """product_id, product_name, category, description, occasion,
                    selling_price_paise, stock_quantity, tax_rate, recipients, featured"""
PUBLIC_ITEMS = """product_id, product_name, quantity, selling_price_paise,
                  discount_paise, tax_rate, tax_amount_paise, total_amount_paise"""
ORDER_FIELDS = """order_id, customer_id, subtotal_paise, discount_paise, tax_amount_paise,
                  total_amount_paise, order_status, payment_status,
                  created_at, completed_at, updated_at"""


def initialize_database():
    config.prepare_directories()
    with connection() as db:
        db.executescript(SCHEMA)
    with connection(write=True) as db:
        order_columns = {row["name"] for row in db.execute("PRAGMA table_info(orders)")}
        if "updated_at" not in order_columns:
            db.execute("ALTER TABLE orders ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''")
            db.execute("""UPDATE orders SET updated_at = COALESCE(
                completed_at, (SELECT verified_at FROM payments WHERE payments.order_id = orders.order_id),
                created_at)""")
        payment_columns = {row["name"] for row in db.execute("PRAGMA table_info(payments)")}
        if "created_at" not in payment_columns:
            db.execute("ALTER TABLE payments ADD COLUMN created_at TEXT NOT NULL DEFAULT ''")
            db.execute("UPDATE payments SET created_at = verified_at")
        if "transaction_reference" not in payment_columns:
            db.execute("ALTER TABLE payments ADD COLUMN transaction_reference TEXT")
            db.execute("UPDATE payments SET transaction_reference = 'LEGACY-' || payment_id")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS payment_reference ON payments(transaction_reference)")
        db.execute("""INSERT INTO order_status_history (order_id, order_status, payment_status, changed_at)
            SELECT order_id, order_status, payment_status, updated_at FROM orders o
            WHERE NOT EXISTS (SELECT 1 FROM order_status_history h WHERE h.order_id = o.order_id)""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS order_history_insert AFTER INSERT ON orders
            BEGIN
                INSERT INTO order_status_history (order_id, order_status, payment_status, changed_at)
                VALUES (NEW.order_id, NEW.order_status, NEW.payment_status, NEW.updated_at);
            END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS order_history_update AFTER UPDATE ON orders
            WHEN NEW.order_status != OLD.order_status OR NEW.payment_status != OLD.payment_status
            BEGIN
                INSERT INTO order_status_history (order_id, order_status, payment_status, changed_at)
                VALUES (NEW.order_id, NEW.order_status, NEW.payment_status, NEW.updated_at);
            END""")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(products)")}
        if "recipients" not in columns:
            db.execute("ALTER TABLE products ADD COLUMN recipients TEXT NOT NULL DEFAULT ''")
        if "featured" not in columns:
            db.execute("ALTER TABLE products ADD COLUMN featured INTEGER NOT NULL DEFAULT 0")
        if db.execute("SELECT 1 FROM setup WHERE key = 'catalogue_recipients_v1'").fetchone():
            return
        seeded = db.execute("SELECT 1 FROM setup WHERE key = 'catalogue'").fetchone()
        empty = not db.execute("SELECT 1 FROM products LIMIT 1").fetchone()
        if empty or seeded:
            import_catalogue(db)
        db.executemany("INSERT OR IGNORE INTO setup VALUES (?)",
                       [("catalogue",), ("catalogue_recipients_v1",)])


def import_catalogue(db):
    with config.CATALOGUE.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            row["selling_price_paise"] = int(Decimal(row.pop("selling_price")) * 100)
            row["purchase_cost_paise"] = int(Decimal(row.pop("purchase_cost")) * 100)
            row["stock_quantity"] = int(row["stock_quantity"])
            product = Product.model_validate(row)
            if not db.execute("SELECT 1 FROM products WHERE product_id = ?", (product.product_id,)).fetchone():
                save_product(db, product)
            else:
                # Keep existing product prices and inventory when adding demo metadata.
                db.execute("""UPDATE products SET recipients = ?, featured = ?
                              WHERE product_id = ? AND product_name = ? AND recipients = '' AND featured = 0""",
                           (product.recipients, product.featured, product.product_id, product.product_name))


def timestamp():
    return config.now().isoformat(timespec="microseconds")


def rows(db, sql, args=()):
    return [dict(row) for row in db.execute(sql, args)]


def save_product(db, product):
    old = db.execute("SELECT stock_quantity FROM products WHERE product_id = ?", (product.product_id,)).fetchone()
    values = product.model_dump(mode="json")
    columns = ", ".join(PRODUCT_FIELDS)
    placeholders = ", ".join("?" for _ in PRODUCT_FIELDS)
    updates = ", ".join(f"{key}=excluded.{key}" for key in PRODUCT_FIELDS[1:])
    db.execute(
        f"INSERT INTO products ({columns}, created_at) VALUES ({placeholders}, ?) "
        f"ON CONFLICT(product_id) DO UPDATE SET {updates}",
        (*(values[field] for field in PRODUCT_FIELDS), timestamp()),
    )
    delta = product.stock_quantity - (old["stock_quantity"] if old else 0)
    if delta:
        record_inventory(db, product.product_id, None, delta, "adjustment")


def record_inventory(db, product_id, order_id, delta, kind):
    db.execute(
        """INSERT INTO inventory_transactions
           (product_id,order_id,quantity_change,transaction_type,created_at) VALUES (?,?,?,?,?)""",
        (product_id, order_id, delta, kind, timestamp()),
    )


def product_details(db, product_id, private=False):
    fields = "*" if private else PUBLIC_PRODUCT
    product = db.execute(
        f"SELECT {fields} FROM products WHERE product_id = ?" + ("" if private else " AND active = 1"),
        (product_id.upper(),),
    ).fetchone()
    if not product:
        raise BusinessError(f"Product {product_id} is unavailable.")
    return dict(product)


def catalogue(private=False, *, available=False, category=None, featured=False):
    if private:
        config.require_owner()
    with connection() as db:
        if private:
            return rows(db, "SELECT * FROM products ORDER BY product_name")
        return rows(db, f"""SELECT {PUBLIC_PRODUCT} FROM products
            WHERE active = 1 AND (NOT ? OR stock_quantity > 0)
            AND (? IS NULL OR category = ? COLLATE NOCASE) AND (NOT ? OR featured = 1)
            ORDER BY product_name""", (available, category, category, featured))


def quote(db, cart, private=False):
    if not cart or len(cart) > 100:
        raise BusinessError("Select between 1 and 100 products.")
    products = []
    for product_id, count in sorted(cart.items()):
        item = OrderItem(product_id=product_id, quantity=count)
        product = product_details(db, item.product_id, private=private)
        if private and not product["active"]:
            raise BusinessError(f"{product['product_name']} is unavailable.")
        if product["stock_quantity"] < count:
            raise BusinessError(f"{product['product_name']} has {product['stock_quantity']} in stock. "
                                "Reduce the quantity or ask for alternatives.")
        products.append({**product, "quantity": count, "discount_paise": 0})
    return calculate_invoice(products)


def quote_signature(summary):
    public_lines = [
        {field: item[field] for field in ("product_id", "product_name", "quantity",
                                          "selling_price_paise", "tax_rate", "discount_paise")}
        for item in summary["items"]
    ]
    return sha256(dumps(public_lines, sort_keys=True).encode()).hexdigest()


def create_order(session_id, cart, details, request_id, expected_signature):
    with connection(write=True) as db:
        existing = db.execute(
            "SELECT order_id FROM orders WHERE request_id = ? AND session_id = ?",
            (request_id, session_id),
        ).fetchone()
        if existing:
            return existing["order_id"]
        order_id = insert_order(db, session_id, cart, details, request_id, expected_signature)
        assign_workflow(db, order_id)
    # The write context has committed before checkout reports success.
    with connection() as db:
        get_order(db, order_id, session_id)
    return order_id


def assign_workflow(db, order_id):
    db.execute("""INSERT OR IGNORE INTO order_workflows (order_id, thread_id, created_at)
                  VALUES (?, ?, ?)""", (order_id, f"order:{uuid4().hex}", timestamp()))
    return db.execute("SELECT thread_id FROM order_workflows WHERE order_id = ?", (order_id,)).fetchone()[0]


def order_workflow(order_id, session_id=None):
    if session_id is None:
        config.require_owner()
    with connection(write=True) as db:
        order = dict(get_order(db, order_id, session_id))
        return assign_workflow(db, order_id), order


def insert_order(db, session_id, cart, details, request_id, expected_signature):
    summary = quote(db, cart, private=True)
    if expected_signature != quote_signature(summary):
        raise BusinessError("The catalogue changed. Review a fresh order summary and confirm it.")
    customer_id = db.execute(
        """INSERT INTO customers(customer_name,phone_number,delivery_address,created_at)
           VALUES (?,?,?,?)""",
        (details.customer_name, details.phone_number, details.delivery_address, timestamp()),
    ).lastrowid
    now = timestamp()
    order_id = db.execute(
        """INSERT INTO orders(customer_id,session_id,subtotal_paise,discount_paise,tax_amount_paise,
               total_amount_paise,order_status,payment_status,created_at,updated_at,request_id)
           VALUES (?,?,?,?,?,?,'pending','unpaid',?,?,?)""",
        (customer_id, session_id, summary["subtotal_paise"], summary["discount_paise"],
         summary["tax_amount_paise"], summary["total_amount_paise"], now, now, request_id),
    ).lastrowid
    for item in summary["items"]:
        db.execute(
            """INSERT INTO order_items(order_id,product_id,product_name,quantity,selling_price_paise,
               purchase_cost_paise,discount_paise,tax_rate,tax_amount_paise,total_amount_paise)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (order_id, item["product_id"], item["product_name"], item["quantity"],
             item["selling_price_paise"], item["purchase_cost_paise"], item["discount_paise"],
             item["tax_rate"], item["tax_amount_paise"], item["total_amount_paise"]),
        )
    return order_id


def list_orders(session_id=None, status=None, order_id=None, start=None, end=None):
    if session_id is None:
        config.require_owner()
    filters = {"session_id": session_id, "order_status": status, "order_id": order_id}
    clauses = [f"{field} = ?" for field, value in filters.items() if value is not None]
    args = [value for value in filters.values() if value is not None]
    if start is not None:
        date_field = "completed_at" if status == "completed" else "created_at"
        clauses.append(f"substr({date_field},1,10) BETWEEN ? AND ?")
        args.extend((start, end))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with connection() as db:
        db.execute("BEGIN")
        result = rows(db, f"""SELECT {ORDER_FIELDS},
            EXISTS(SELECT 1 FROM invoices WHERE invoices.order_id = orders.order_id) AS invoice_available
            FROM orders{where} ORDER BY order_id DESC""", args)
        for order in result:
            order["items"] = rows(db, f"SELECT {PUBLIC_ITEMS} FROM order_items WHERE order_id = ?", (order["order_id"],))
            if session_id is not None:
                order["history"] = rows(db, """SELECT history_id, order_status, payment_status
                    FROM order_status_history WHERE order_id = ? ORDER BY history_id""", (order["order_id"],))
            if session_id is None:
                order["customer"] = dict(db.execute(
                    "SELECT customer_name, phone_number, delivery_address FROM customers WHERE customer_id = ?",
                    (order["customer_id"],),
                ).fetchone())
        return result


def get_order(db, order_id, session_id=None):
    query = "SELECT * FROM orders WHERE order_id = ?"
    args = (order_id,)
    if session_id is not None:
        query += " AND session_id = ?"
        args += (session_id,)
    row = db.execute(query, args).fetchone()
    if row is None:
        raise BusinessError("Order not found.")
    return row


def transition(order_id, new_status, session_id=None):
    if new_status != "cancelled" or session_id is None:
        config.require_owner()
    with connection(write=True) as db:
        order = get_order(db, order_id, session_id)
        if order["order_status"] == new_status:
            return order
        allowed = {
            "approved": ("pending",), "rejected": ("pending",), "cancelled": ("pending",),
        }
        if order["order_status"] not in allowed[new_status] or order["payment_status"] != "unpaid":
            raise BusinessError("This order cannot be changed from its current status.")
        if new_status == "approved":
            unavailable = db.execute("""SELECT i.product_name FROM order_items i JOIN products p USING (product_id)
                WHERE i.order_id = ? AND (p.active = 0 OR p.stock_quantity < i.quantity) LIMIT 1""",
                (order_id,)).fetchone()
            if unavailable:
                raise BusinessError(f"Insufficient stock for {unavailable['product_name']}. The order is still pending.")
        db.execute("UPDATE orders SET order_status = ?, updated_at = ? WHERE order_id = ?",
                   (new_status, timestamp(), order_id))
    with connection() as db:
        saved = get_order(db, order_id, session_id)
        if saved["order_status"] != new_status and not (
            new_status == "approved" and saved["order_status"] == "completed"
        ):
            raise BusinessError("The order changed. Check its latest status.")
        return saved


def verify_payment(order_id, method):
    config.require_owner()
    payment = Payment(order_id=order_id, payment_method=method)
    with connection(write=True) as db:
        order = get_order(db, order_id)
        if order["payment_status"] == "verified":
            existing = db.execute("SELECT payment_id, payment_method FROM payments WHERE order_id = ?", (order_id,)).fetchone()
            if not existing or existing["payment_method"].casefold() != payment.payment_method.casefold():
                raise BusinessError("Payment already verified with a different method.")
            return existing["payment_id"]
        if order["order_status"] != "approved":
            raise BusinessError("Approve the order before verifying payment.")
        verified = timestamp()
        payment_id = db.execute(
            """INSERT INTO payments(order_id,payment_method,payment_amount_paise,payment_status,
                                    created_at,verified_at,transaction_reference)
               VALUES (?,?,?,'verified',?,?,?)""",
            (order_id, payment.payment_method, order["total_amount_paise"], verified, verified,
             f"SIM-{uuid4().hex.upper()}"),
        ).lastrowid
        db.execute("UPDATE orders SET payment_status = 'verified', updated_at = ? WHERE order_id = ?",
                   (verified, order_id))
        return payment_id


def complete_sale(order_id):
    config.require_owner()
    from accounting import make_sales_record

    with connection(write=True) as db:
        order = get_order(db, order_id)
        if order["order_status"] == "completed":
            return
        if order["order_status"] != "approved" or order["payment_status"] != "verified":
            raise BusinessError("The order must be approved and payment verified before completion.")
        verified = db.execute("""SELECT 1 FROM payments WHERE order_id = ? AND payment_status = 'verified'
                                 AND payment_amount_paise = ?""", (order_id, order["total_amount_paise"])).fetchone()
        if not verified:
            raise BusinessError("No verified payment record matches the order total.")
        items = rows(db, "SELECT * FROM order_items WHERE order_id = ?", (order_id,))
        for item in items:
            updated = db.execute(
                """UPDATE products SET stock_quantity = stock_quantity - ?
                   WHERE product_id = ? AND active = 1 AND stock_quantity >= ?""",
                (item["quantity"], item["product_id"], item["quantity"]),
            )
            if not updated.rowcount:
                raise BusinessError(f"Insufficient stock for {item['product_name']}. No sale was recorded.")
            record_inventory(db, item["product_id"], order_id, -item["quantity"], "sale")
        completed = timestamp()
        number = invoice_number(order_id, completed)
        invoice_id = db.execute(
            """INSERT INTO invoices(invoice_number,order_id,customer_id,invoice_date,subtotal_paise,
               discount_paise,tax_amount_paise,total_amount_paise,pdf_path) VALUES (?,?,?,?,?,?,?,?,?)""",
            (number, order_id, order["customer_id"], completed, order["subtotal_paise"],
             order["discount_paise"], order["tax_amount_paise"], order["total_amount_paise"], f"{number}.pdf"),
        ).lastrowid
        sale = make_sales_record(order, items, invoice_id)
        db.execute(
            """INSERT INTO sales_records(order_id,invoice_id,taxable_sales_paise,tax_amount_paise,
                   invoice_total_paise,cost_of_goods_sold_paise,gross_profit_paise,customer_id,sale_date)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (*sale.model_dump().values(), order["customer_id"], completed),
        )
        db.execute("UPDATE orders SET order_status = 'completed', completed_at = ?, updated_at = ? WHERE order_id = ?",
                   (completed, completed, order_id))


def invoice_data(order_id, session_id=None):
    if session_id is None:
        config.require_owner()
    with connection() as db:
        get_order(db, order_id, session_id)
        invoice = db.execute(
            """SELECT i.*, c.customer_name, c.delivery_address, o.payment_status, p.payment_method
               FROM invoices i JOIN customers c ON c.customer_id=i.customer_id
               JOIN orders o ON o.order_id=i.order_id JOIN payments p ON p.order_id=i.order_id
               WHERE i.order_id = ?""", (order_id,),
        ).fetchone()
        if not invoice:
            raise BusinessError("An invoice is available once the sale is completed.")
        items = rows(db, f"SELECT {PUBLIC_ITEMS} FROM order_items WHERE order_id = ?", (order_id,))
        return dict(invoice), items, invoice["delivery_address"]


def update_inventory(product_id, change, expected_quantity, request_id):
    config.require_owner()
    with connection(write=True) as db:
        if db.execute("SELECT 1 FROM owner_actions WHERE request_id = ?", (request_id,)).fetchone():
            return
        product = product_details(db, product_id, private=True)
        current = product["stock_quantity"]
        if current != expected_quantity:
            raise BusinessError("Stock changed. Request the adjustment again and review the new quantity.")
        updated = current + change
        if not 0 <= updated <= 1000000:
            raise BusinessError("The adjustment must leave between 0 and 1,000,000 units in stock.")
        db.execute("UPDATE products SET stock_quantity = ? WHERE product_id = ?", (updated, product_id))
        record_inventory(db, product_id, None, change, "adjustment")
        db.execute("INSERT INTO owner_actions VALUES (?)", (request_id,))


def get_invoice_records():
    config.require_owner()
    with connection() as db:
        return rows(db, """SELECT invoice_number, order_id, invoice_date, total_amount_paise
                          FROM invoices ORDER BY invoice_id DESC""")
