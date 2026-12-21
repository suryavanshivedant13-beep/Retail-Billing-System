from flask import Flask, render_template, request, redirect, session, flash, url_for, send_file
import os
import random
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

import psycopg2
import psycopg2.extras
import barcode
from barcode.writer import ImageWriter
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "change-this-secret-key")

# ================= DATABASE CONFIGURATION =================
# Keep these values aligned with your PostgreSQL installation.
DB_CONFIG = {
    "host": "localhost",
    "database": "retail_pro",
    "user": "postgres",
    "password": "7387",
}


def get_db_connection():
    return psycopg2.connect(**DB_CONFIG)


def init_db():
    """
    Create the required tables if they do not exist.
    Also adds the username column to an older users table, which fixes:
    psycopg2.errors.UndefinedColumn: column "username" does not exist
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                fullname VARCHAR(100),
                username VARCHAR(100) UNIQUE,
                password VARCHAR(255)
            )
        """)

        # Migrate older users tables without deleting existing records.
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS fullname VARCHAR(100)")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS username VARCHAR(100)")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS password VARCHAR(255)")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id SERIAL PRIMARY KEY,
                pname VARCHAR(150) NOT NULL,
                category VARCHAR(100),
                barcode VARCHAR(20) UNIQUE NOT NULL,
                cost_price NUMERIC(10,2) NOT NULL DEFAULT 0,
                selling_price NUMERIC(10,2) NOT NULL DEFAULT 0,
                stock_qty INTEGER NOT NULL DEFAULT 0
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS bills (
                id SERIAL PRIMARY KEY,
                total_amount NUMERIC(10,2) NOT NULL DEFAULT 0,
                bill_date DATE NOT NULL DEFAULT CURRENT_DATE
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS bill_items (
                id SERIAL PRIMARY KEY,
                bill_id INTEGER NOT NULL REFERENCES bills(id) ON DELETE CASCADE,
                pname VARCHAR(150) NOT NULL,
                qty INTEGER NOT NULL,
                price NUMERIC(10,2) NOT NULL,
                discount NUMERIC(5,2) NOT NULL DEFAULT 0,
                total NUMERIC(10,2) NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id SERIAL PRIMARY KEY,
                product_id INTEGER REFERENCES products(id),
                qty_sold INTEGER NOT NULL,
                total_amount NUMERIC(10,2) NOT NULL,
                discount NUMERIC(5,2) NOT NULL DEFAULT 0,
                sale_date DATE NOT NULL DEFAULT CURRENT_DATE,
                bill_id INTEGER REFERENCES bills(id) ON DELETE SET NULL
            )
        """)

        # Add bill_id to older transactions tables, if needed.
        cur.execute(
            "ALTER TABLE transactions ADD COLUMN IF NOT EXISTS bill_id INTEGER REFERENCES bills(id) ON DELETE SET NULL"
        )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


def as_money(value, default=Decimal("0")):
    try:
        return Decimal(str(value if value not in (None, "") else default))
    except (InvalidOperation, ValueError, TypeError):
        return default


# ================= BARCODE HELPERS =================
def generate_barcode(cur):
    for _ in range(1000):
        code = str(random.randint(100000, 999999))
        cur.execute("SELECT 1 FROM products WHERE barcode=%s", (code,))
        if cur.fetchone() is None:
            return code
    raise RuntimeError("Could not generate a unique barcode. Try again.")


def save_barcode_image(code):
    folder = os.path.join("static", "barcodes")
    os.makedirs(folder, exist_ok=True)

    code128 = barcode.get_barcode_class("code128")
    barcode_obj = code128(code, writer=ImageWriter())
    # python-barcode appends .png automatically.
    return barcode_obj.save(os.path.join(folder, code))


def create_sticker_pdf(product):
    folder = os.path.join("static", "barcodes")
    os.makedirs(folder, exist_ok=True)
    file_path = os.path.join(folder, f"{product['barcode']}.pdf")

    c = canvas.Canvas(file_path, pagesize=(50 * mm, 25 * mm))
    c.setFont("Helvetica", 6)
    c.drawCentredString(25 * mm, 21 * mm, str(product["pname"])[:24])

    img_path = os.path.join(folder, f"{product['barcode']}.png")
    if os.path.exists(img_path):
        c.drawImage(img_path, 5 * mm, 7 * mm, width=40 * mm, height=10 * mm,
                    preserveAspectRatio=True, anchor="c", mask="auto")
    else:
        c.setFont("Helvetica", 6)
        c.drawCentredString(25 * mm, 12 * mm, "Barcode image not found")

    c.setFont("Helvetica", 5)
    c.drawCentredString(25 * mm, 4 * mm, str(product["barcode"]))
    c.setFont("Helvetica-Bold", 7)
    c.drawRightString(47 * mm, 4 * mm, f"Rs. {product['selling_price']}")
    c.save()
    return file_path


# ================= LOGIN =================
@app.route("/", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        try:
            cur.execute(
                "SELECT * FROM users WHERE username=%s AND password=%s",
                (username, password),
            )
            user = cur.fetchone()
        finally:
            cur.close()
            conn.close()

        if user:
            session.clear()
            session["username"] = user["username"]
            session["fullname"] = user["fullname"] or user["username"]
            return redirect(url_for("dashboard"))

        flash("Invalid username or password.")

    return render_template("login.html")


# ================= REGISTER =================
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        fullname = (request.form.get("fullname") or "").strip()
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not fullname or not username or not password:
            flash("Please fill in all fields.")
            return redirect(url_for("register"))

        conn = get_db_connection()
        cur = conn.cursor()
        try:
            cur.execute("SELECT 1 FROM users WHERE username=%s", (username,))
            if cur.fetchone():
                flash("Username already exists. Please choose another.")
                return redirect(url_for("register"))

            # The retail_pro database uses fullname, username, and password.
            cur.execute(
                """
                INSERT INTO users (fullname, username, password)
                VALUES (%s, %s, %s)
                """,
                (fullname, username, password),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()
            conn.close()

        flash("Registration successful. Please log in.")
        return redirect(url_for("login"))

    return render_template("register.html")


# ================= DASHBOARD =================
@app.route("/dashboard")
def dashboard():
    if "username" not in session:
        return redirect(url_for("login"))
    return render_template("dashboard.html", fullname=session.get("fullname", ""))


# ================= PURCHASES / INVENTORY =================
@app.route("/purchases", methods=["GET", "POST"])
def purchases():
    if "username" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    try:
        if request.method == "POST":
            pname = (request.form.get("pname") or "").strip()
            category = (request.form.get("category") or "").strip()
            cost = as_money(request.form.get("cost"))
            selling_price = as_money(request.form.get("mrp"))
            try:
                qty = int(request.form.get("qty") or 0)
            except ValueError:
                qty = 0

            if not pname or cost < 0 or selling_price < 0 or qty < 0:
                flash("Enter valid product details.")
                return redirect(url_for("purchases"))

            barcode_value = generate_barcode(cur)
            save_barcode_image(barcode_value)

            cur.execute("""
                INSERT INTO products
                    (pname, category, barcode, cost_price, selling_price, stock_qty)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (pname, category, barcode_value, cost, selling_price, qty))
            conn.commit()
            flash("Product added successfully.")
            return redirect(url_for("purchases"))

        cur.execute("SELECT * FROM products ORDER BY id DESC")
        products = cur.fetchall()
        return render_template("purchases.html", products=products)
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


@app.route("/print_barcode/<int:id>")
def print_barcode(id):
    if "username" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    try:
        cur.execute("SELECT * FROM products WHERE id=%s", (id,))
        product = cur.fetchone()
    finally:
        cur.close()
        conn.close()

    if not product:
        flash("Product not found.")
        return redirect(url_for("purchases"))

    pdf_path = create_sticker_pdf(product)
    return send_file(os.path.abspath(pdf_path), as_attachment=False, mimetype="application/pdf")


# ================= TRANSACTION / CURRENT BILL =================
@app.route("/transaction", methods=["GET", "POST"])
def transaction():
    if "username" not in session:
        return redirect(url_for("login"))

    if "bill_items" not in session:
        session["bill_items"] = []

    if request.method == "POST":
        barcode_value = (request.form.get("barcode") or "").strip()
        try:
            qty = int(request.form.get("qty_sold") or 0)
            discount = as_money(request.form.get("discount"))
        except (TypeError, ValueError):
            flash("Enter a valid quantity and discount.")
            return redirect(url_for("transaction"))

        if not barcode_value or qty <= 0 or discount < 0 or discount > 100:
            flash("Enter a valid barcode, quantity, and discount (0-100).")
            return redirect(url_for("transaction"))

        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        try:
            cur.execute("SELECT * FROM products WHERE barcode=%s", (barcode_value,))
            product = cur.fetchone()
            if not product:
                flash("Product barcode not found.")
                return redirect(url_for("transaction"))

            # Reserve quantities already present in the current bill.
            already_in_bill = sum(
                int(item.get("qty_sold", 0))
                for item in session["bill_items"]
                if item.get("barcode") == barcode_value
            )
            if int(product["stock_qty"]) < qty + already_in_bill:
                flash("Insufficient stock.")
                return redirect(url_for("transaction"))

            unit_price = as_money(product["selling_price"])
            item_subtotal = unit_price * qty
            item_total = item_subtotal * (Decimal("1") - discount / Decimal("100"))

            items = list(session["bill_items"])
            items.append({
                "product_id": product["id"],
                "barcode": product["barcode"],
                "pname": product["pname"],
                "qty_sold": qty,
                "unit_price": float(unit_price),
                "total_amount": round(float(item_total), 2),
                "discount": float(discount),
            })
            session["bill_items"] = items
            session.modified = True
        finally:
            cur.close()
            conn.close()

        return redirect(url_for("transaction"))

    items = session.get("bill_items", [])
    subtotal = sum(float(i["unit_price"]) * int(i["qty_sold"]) for i in items)
    discount_total = sum(
        (float(i["unit_price"]) * int(i["qty_sold"])) * float(i["discount"]) / 100
        for i in items
    )
    grand_total = subtotal - discount_total

    return render_template(
        "transaction.html",
        items=items,
        subtotal=round(subtotal, 2),
        discount=round(discount_total, 2),
        grand_total=round(grand_total, 2),
    )


# Remove one item from the current, not-yet-saved bill.
@app.route("/remove_bill_item/<int:index>")
def remove_bill_item(index):
    if "username" not in session:
        return redirect(url_for("login"))

    items = list(session.get("bill_items", []))
    if 0 <= index < len(items):
        items.pop(index)
        session["bill_items"] = items
        session.modified = True
    return redirect(url_for("transaction"))


# Legacy route kept for templates that still link to /delete_item/<id>.
# It deletes a saved transaction and restores its stock.
@app.route("/delete_item/<int:id>")
def delete_item(id):
    if "username" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT product_id, qty_sold FROM transactions WHERE id=%s", (id,))
        item = cur.fetchone()
        if item:
            cur.execute(
                "UPDATE products SET stock_qty = stock_qty + %s WHERE id=%s",
                (item[1], item[0]),
            )
            cur.execute("DELETE FROM transactions WHERE id=%s", (id,))
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()

    return redirect(url_for("transaction"))


# ================= SAVE BILL =================
@app.route("/save_bill", methods=["GET", "POST"])
def save_bill():
    if "username" not in session:
        return redirect(url_for("login"))

    items = session.get("bill_items", [])
    if not items:
        flash("There are no items to save.")
        return redirect(url_for("transaction"))

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        # Re-check stock inside the save transaction to avoid selling unavailable stock.
        for item in items:
            cur.execute(
                "SELECT stock_qty FROM products WHERE id=%s FOR UPDATE",
                (item["product_id"],),
            )
            row = cur.fetchone()
            if not row or int(row[0]) < int(item["qty_sold"]):
                raise ValueError(f"Insufficient stock for {item['pname']}.")

        grand_total = sum(float(item["total_amount"]) for item in items)
        cur.execute("""
            INSERT INTO bills (total_amount, bill_date)
            VALUES (%s, CURRENT_DATE)
            RETURNING id
        """, (grand_total,))
        bill_id = cur.fetchone()[0]

        for item in items:
            cur.execute("""
                INSERT INTO bill_items (bill_id, pname, qty, price, discount, total)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (
                bill_id,
                item["pname"],
                int(item["qty_sold"]),
                as_money(item["unit_price"]),
                as_money(item["discount"]),
                as_money(item["total_amount"]),
            ))

            cur.execute("""
                INSERT INTO transactions
                    (product_id, qty_sold, total_amount, discount, sale_date, bill_id)
                VALUES (%s, %s, %s, %s, CURRENT_DATE, %s)
            """, (
                item["product_id"],
                int(item["qty_sold"]),
                as_money(item["total_amount"]),
                as_money(item["discount"]),
                bill_id,
            ))

            cur.execute("""
                UPDATE products
                SET stock_qty = stock_qty - %s
                WHERE id = %s
            """, (int(item["qty_sold"]), item["product_id"]))

        conn.commit()
    except ValueError as exc:
        conn.rollback()
        flash(str(exc))
        return redirect(url_for("transaction"))
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()

    session["last_bill_id"] = bill_id
    session["bill_items"] = []
    session.modified = True
    flash(f"Bill #{bill_id} saved successfully.")
    return redirect(url_for("transaction"))


# ================= PRINT BILL =================
@app.route("/print_bill")
def print_bill():
    if "username" not in session:
        return redirect(url_for("login"))

    items = session.get("bill_items", [])
    subtotal = sum(float(i["unit_price"]) * int(i["qty_sold"]) for i in items)
    discount_total = sum(
        (float(i["unit_price"]) * int(i["qty_sold"])) * float(i["discount"]) / 100
        for i in items
    )
    grand_total = subtotal - discount_total
    bill_date = datetime.today().strftime("%d-%m-%Y")

    return render_template(
        "billprint.html",
        items=items,
        subtotal=round(subtotal, 2),
        discount=round(discount_total, 2),
        grand_total=round(grand_total, 2),
        bill_date=bill_date,
        bill_id=None,
    )


@app.route("/new_bill")
def new_bill():
    if "username" not in session:
        return redirect(url_for("login"))
    session["bill_items"] = []
    session.modified = True
    return redirect(url_for("transaction"))


# ================= REPORTS =================
@app.route("/reports")
def reports():
    if "username" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    try:
        cur.execute("SELECT COALESCE(SUM(total_amount), 0) FROM bills")
        total_sales = cur.fetchone()[0] or 0

        cur.execute("SELECT COUNT(*) FROM bills")
        total_bills = cur.fetchone()[0] or 0

        cur.execute("""
            SELECT COALESCE(SUM((p.selling_price - p.cost_price) * t.qty_sold), 0)
            FROM transactions t
            JOIN products p ON t.product_id = p.id
        """)
        total_profit = cur.fetchone()[0] or 0

        cur.execute("""
            SELECT t.id, t.total_amount, t.sale_date, p.pname
            FROM transactions t
            JOIN products p ON t.product_id = p.id
            ORDER BY t.id DESC
            LIMIT 10
        """)
        transactions = cur.fetchall()
    finally:
        cur.close()
        conn.close()

    # No GST is added to customer bills; this value is only a legacy display variable.
    return render_template(
        "reports.html",
        total_sales=total_sales,
        total_bills=total_bills,
        total_profit=total_profit,
        tax=0,
        transactions=transactions,
    )


# ================= SETTINGS =================
@app.route("/settings", methods=["GET", "POST"])
def settings():
    if "username" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        if request.method == "POST":
            new_username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            if new_username and new_username != session["username"]:
                cur.execute("SELECT 1 FROM users WHERE username=%s", (new_username,))
                if cur.fetchone():
                    flash("That username is already in use.")
                    return redirect(url_for("settings"))

                cur.execute(
                    "UPDATE users SET username=%s WHERE username=%s",
                    (new_username, session["username"]),
                )
                session["username"] = new_username

            if new_password:
                cur.execute(
                    "UPDATE users SET password=%s WHERE username=%s",
                    (new_password, session["username"]),
                )

            conn.commit()
            flash("Settings updated successfully.")
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()

    return render_template("setting.html")


# ================= DAY CLOSE =================
@app.route("/dayclose")
def dayclose():
    if "username" not in session:
        return redirect(url_for("login"))

    current_day = session.get("current_day") or datetime.today().strftime("%Y-%m-%d")
    current_date = datetime.strptime(current_day, "%Y-%m-%d").date()

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT COALESCE(SUM(total_amount), 0), COUNT(*)
            FROM bills
            WHERE bill_date = %s
        """, (current_date,))
        total_sales, total_bills = cur.fetchone()
    finally:
        cur.close()
        conn.close()

    session["last_dayclose"] = {
        "date": current_day,
        "total_sales": float(total_sales or 0),
        "total_bills": int(total_bills or 0),
    }
    session.pop("bill_items", None)
    session["current_day"] = (current_date + timedelta(days=1)).strftime("%Y-%m-%d")

    return render_template(
        "dayclose.html",
        close_date=current_day,
        total_sales=total_sales or 0,
        total_bills=total_bills or 0,
    )


# ================= LOGOUT =================
@app.route("/final_logout")
def final_logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ================= RUN =================
if __name__ == "__main__":
    # Create/migrate required tables before the app starts.
    init_db()
    app.run(debug=True)
