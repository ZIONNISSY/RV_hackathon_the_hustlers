import os
import re
import sqlite3
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage
from functools import wraps

from flask import Flask, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SESSION_SECRET", "dev-only-change-me")
DB_PATH = os.environ.get("DATABASE_PATH", "store.db")


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    conn = g.pop("db", None)
    if conn:
        conn.close()


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('owner','user')), email TEXT);
    CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, stock INTEGER NOT NULL CHECK(stock>=0), minimum INTEGER NOT NULL CHECK(minimum>=0), supplier TEXT NOT NULL, low_alert INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS stock_movements(id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id), kind TEXT NOT NULL, quantity INTEGER NOT NULL, note TEXT, created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS delivery_persons(id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT NOT NULL, vehicle TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id), quantity INTEGER NOT NULL, customer TEXT NOT NULL, pickup TEXT NOT NULL, address TEXT NOT NULL, order_date TEXT NOT NULL, expected TEXT NOT NULL, person_id INTEGER NOT NULL REFERENCES delivery_persons(id), status TEXT NOT NULL DEFAULT 'Order Placed', delivered INTEGER NOT NULL DEFAULT 0, lat REAL, lng REAL, demo INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE IF NOT EXISTS locations(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id), lat REAL NOT NULL, lng REAL NOT NULL, recorded_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS status_history(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id), status TEXT NOT NULL, created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY, message TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS alert_log(id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id), outcome TEXT NOT NULL, detail TEXT, created_at TEXT NOT NULL);
    """)
    # Remove only the two built-in demo logins once when upgrading an older database.
    if not conn.execute("SELECT 1 FROM app_meta WHERE key='removed_demo_accounts'").fetchone():
        conn.execute("DELETE FROM users WHERE username IN ('owner','user')")
        conn.execute("INSERT INTO app_meta(key,value) VALUES('removed_demo_accounts','1')")
    if conn.execute("SELECT count(*) FROM products").fetchone()[0] == 0:
        products = [("Filter Coffee Beans", "Grocery", 28, 8, "Mysore Coffee Co."), ("Bamboo Water Bottle", "Lifestyle", 12, 5, "Green Living Works"), ("Notebook Set", "Stationery", 4, 5, "Paper & Pine")]
        conn.executemany("INSERT INTO products(name,category,stock,minimum,supplier) VALUES(?,?,?,?,?)", products)
        people = [("Aarav Nair", "+91 90000 10001", "KA-05-DEMO-1001"), ("Mira Rao", "+91 90000 10002", "KA-03-DEMO-1002"), ("Kabir Shah", "+91 90000 10003", "KA-51-DEMO-1003")]
        conn.executemany("INSERT INTO delivery_persons(name,phone,vehicle) VALUES(?,?,?)", people)
        addresses = [(1,"Nisha Menon","Jayanagar 4th Block","12th Main, Indiranagar",12.9250,77.5838,12.9784,77.6408), (2,"Dev Iyer","Indiranagar Metro","100 Feet Road, Indiranagar",12.9719,77.6412,12.9784,77.6408), (3,"Tara Das","Whitefield Store","Hope Farm Junction, Whitefield",12.9698,77.7500,12.9947,77.7580), (1,"Rohan Kulkarni","Electronic City Hub","Neeladri Road, Electronic City",12.8452,77.6602,12.8399,77.6770), (2,"Anya Joseph","RR Nagar Depot","BEML Layout, RR Nagar",12.9279,77.5197,12.9206,77.5180)]
        for i, (pid, customer, pickup, address, a, b, lat, lng) in enumerate(addresses):
            status = ["Out for Delivery", "On the Way", "Delayed", "Delivered", "Order Placed"][i]
            expected = (datetime.now() + timedelta(hours=i + 2)).strftime("%Y-%m-%d %H:%M")
            cur = conn.execute("INSERT INTO orders(product_id,quantity,customer,pickup,address,order_date,expected,person_id,status,delivered,lat,lng,demo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1)", (pid, 1 + i % 2, customer, pickup, address, now(), expected, i % 3 + 1, status, int(status == "Delivered"), lat, lng))
            oid = cur.lastrowid
            for s in ["Order Placed", "Picked Up", "On the Way", "Out for Delivery", "Delivered"]:
                conn.execute("INSERT INTO status_history(order_id,status,created_at) VALUES(?,?,?)", (oid, s, now() if s == status else "Awaiting update"))
            conn.execute("INSERT INTO locations(order_id,lat,lng,recorded_at) VALUES(?,?,?,?)", (oid, a, b, now()))
        conn.commit()
    conn.commit()
    conn.close()


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapped


def owner_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        if session.get("role") != "owner":
            flash("Owner access is required for that action.", "warning")
            return redirect(url_for("deliveries"))
        return fn(*args, **kwargs)
    return wrapped


@app.context_processor
def shared_data():
    if session.get("user_id"):
        return {"unread_count": db().execute("SELECT count(*) FROM notifications WHERE seen=0").fetchone()[0]}
    return {"unread_count": 0}


def stock_alert(product_id):
    conn = db()
    p = conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
    low = p["stock"] <= p["minimum"]
    if low and not p["low_alert"]:
        msg = f"Low stock: {p['name']} has {p['stock']} left (minimum {p['minimum']})."
        conn.execute("INSERT INTO notifications(message,kind,created_at) VALUES(?,?,?)", (msg, "stock", now()))
        owner = conn.execute("SELECT email FROM users WHERE role='owner' LIMIT 1").fetchone()
        outcome, detail = "skipped", "Gmail SMTP secrets or owner email not configured"
        if owner and owner["email"] and os.environ.get("GMAIL_ADDRESS") and os.environ.get("GMAIL_APP_PASSWORD"):
            try:
                mail = EmailMessage(); mail["Subject"] = "Stock alert"; mail["From"] = os.environ["GMAIL_ADDRESS"]; mail["To"] = owner["email"]; mail.set_content(msg)
                with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
                    smtp.login(os.environ["GMAIL_ADDRESS"], os.environ["GMAIL_APP_PASSWORD"]); smtp.send_message(mail)
                outcome, detail = "sent", "Email sent"
            except Exception as exc:
                outcome, detail = "failed", str(exc)[:300]
        conn.execute("INSERT INTO alert_log(product_id,outcome,detail,created_at) VALUES(?,?,?,?)", (product_id, outcome, detail, now()))
        conn.execute("UPDATE products SET low_alert=1 WHERE id=?", (product_id,))
        flash(msg + (" Email: " + outcome + "."), "warning")
    elif not low:
        conn.execute("UPDATE products SET low_alert=0 WHERE id=?", (product_id,))


@app.route("/", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("deliveries"))
    if request.method == "POST":
        username, password = request.form.get("username", "").strip(), request.form.get("password", "")
        user = db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear(); session.update(user_id=user["id"], username=user["username"], role=user["role"])
            return redirect(url_for("deliveries"))
        flash("Username or password is incorrect.", "danger")
    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if session.get("user_id"):
        return redirect(url_for("deliveries"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if not re.fullmatch(r"[A-Za-z0-9_]{3,40}", username):
            flash("Use 3–40 letters, numbers, or underscores for your username.", "danger")
        elif len(password) < 8:
            flash("Choose a password with at least 8 characters.", "danger")
        elif password != confirm:
            flash("The passwords do not match.", "danger")
        elif db().execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            flash("That username is already taken.", "danger")
        else:
            role = "owner" if db().execute("SELECT count(*) FROM users").fetchone()[0] == 0 else "user"
            cur = db().execute("INSERT INTO users(username,password_hash,role,email) VALUES(?,?,?,?)", (username, generate_password_hash(password), role, ""))
            db().commit()
            session.clear()
            session.update(user_id=cur.lastrowid, username=username, role=role)
            flash("Your account is ready. You are the owner." if role == "owner" else "Your account is ready.", "success")
            return redirect(url_for("deliveries"))
    return render_template("register.html")


@app.get("/logout")
def logout():
    session.clear(); return redirect(url_for("login"))


@app.get("/deliveries")
@login_required
def deliveries():
    rows = db().execute("SELECT o.*,p.name product,d.name person,d.phone,d.vehicle FROM orders o JOIN products p ON p.id=o.product_id JOIN delivery_persons d ON d.id=o.person_id ORDER BY o.id DESC").fetchall()
    histories = {r["id"]: db().execute("SELECT status,created_at FROM status_history WHERE order_id=? ORDER BY id", (r["id"],)).fetchall() for r in rows}
    products = [dict(row) for row in db().execute("SELECT * FROM products ORDER BY name").fetchall()]
    people = [dict(row) for row in db().execute("SELECT * FROM delivery_persons ORDER BY name").fetchall()]
    return render_template("deliveries.html", orders=rows, histories=histories, product_options=products, delivery_people=people)


@app.get("/api/locations")
@login_required
def api_locations():
    rows = db().execute("SELECT o.id,o.customer,o.pickup,o.address,o.lat dest_lat,o.lng dest_lng,o.status,d.name,l.lat,l.lng,l.recorded_at FROM orders o JOIN delivery_persons d ON d.id=o.person_id LEFT JOIN locations l ON l.id=(SELECT max(id) FROM locations WHERE order_id=o.id) WHERE o.delivered=0").fetchall()
    pickup_coords = {"Jayanagar 4th Block": (12.9250, 77.5838), "Indiranagar Metro": (12.9719, 77.6412), "Whitefield Store": (12.9698, 77.7500), "Electronic City Hub": (12.8452, 77.6602), "RR Nagar Depot": (12.9279, 77.5197)}
    return jsonify([dict(r, pickup_lat=pickup_coords.get(r["pickup"], (12.9716, 77.5946))[0], pickup_lng=pickup_coords.get(r["pickup"], (12.9716, 77.5946))[1], demo=True) for r in rows])


@app.route("/inventory")
@login_required
def inventory():
    products = [dict(row) for row in db().execute("SELECT * FROM products ORDER BY name").fetchall()]
    logs = db().execute("SELECT a.*,p.name product FROM alert_log a JOIN products p ON p.id=a.product_id ORDER BY a.id DESC LIMIT 20").fetchall()
    notifications = db().execute("SELECT * FROM notifications ORDER BY id DESC LIMIT 10").fetchall()
    db().execute("UPDATE notifications SET seen=1")
    return render_template("inventory.html", products=products, logs=logs, notifications=notifications)


@app.post("/products")
@owner_required
def save_product():
    try:
        name=request.form.get("name", "").strip(); category=request.form.get("category", "").strip(); supplier=request.form.get("supplier", "").strip()
        stock=int(request.form.get("stock", "")); minimum=int(request.form.get("minimum", "")); pid=request.form.get("id", "")
        if not name or not category or not supplier or stock < 0 or minimum < 0: raise ValueError()
        if pid:
            db().execute("UPDATE products SET name=?,category=?,stock=?,minimum=?,supplier=? WHERE id=?", (name,category,stock,minimum,supplier,int(pid)))
            flash("Product updated.", "success")
        else:
            cur=db().execute("INSERT INTO products(name,category,stock,minimum,supplier) VALUES(?,?,?,?,?)",(name,category,stock,minimum,supplier)); pid=cur.lastrowid
            flash("Product added.", "success")
        stock_alert(int(pid)); db().commit()
    except (ValueError, TypeError):
        db().rollback(); flash("Enter a name, category, supplier, and whole non-negative stock levels.", "danger")
    return redirect(url_for("inventory"))


@app.post("/stock")
@owner_required
def stock_movement():
    try:
        pid=int(request.form.get("product_id", "")); qty=int(request.form.get("quantity", "")); kind=request.form.get("kind", "")
        p=db().execute("SELECT * FROM products WHERE id=?",(pid,)).fetchone()
        if not p or qty <= 0 or kind not in ("in","out"): raise ValueError()
        if kind == "out" and qty > p["stock"]: raise ValueError()
        delta=qty if kind == "in" else -qty
        db().execute("UPDATE products SET stock=stock+? WHERE id=?",(delta,pid))
        db().execute("INSERT INTO stock_movements(product_id,kind,quantity,note,created_at) VALUES(?,?,?,?,?)",(pid,kind,qty,request.form.get("note", "")[:120],now()))
        stock_alert(pid); db().commit(); flash("Stock movement recorded.","success")
    except (ValueError, TypeError):
        db().rollback(); flash("Choose a product and enter a positive whole quantity that is available.","danger")
    return redirect(url_for("inventory"))


@app.post("/orders")
@owner_required
def create_order():
    try:
        pid=int(request.form.get("product_id", "")); qty=int(request.form.get("quantity", "")); person=int(request.form.get("person_id", ""))
        customer=request.form.get("customer", "").strip(); pickup=request.form.get("pickup", "").strip(); address=request.form.get("address", "").strip(); expected=request.form.get("expected", "")
        p=db().execute("SELECT * FROM products WHERE id=?",(pid,)).fetchone()
        if not p or not customer or not pickup or not address or not expected or qty<=0 or qty>p["stock"]: raise ValueError()
        if not db().execute("SELECT 1 FROM delivery_persons WHERE id=?",(person,)).fetchone(): raise ValueError()
        cur=db().execute("INSERT INTO orders(product_id,quantity,customer,pickup,address,order_date,expected,person_id,status,demo) VALUES(?,?,?,?,?,?,?,?, 'Order Placed',1)",(pid,qty,customer,pickup,address,now(),expected,person))
        oid=cur.lastrowid; db().execute("UPDATE products SET stock=stock-? WHERE id=?",(qty,pid)); db().execute("INSERT INTO stock_movements(product_id,kind,quantity,note,created_at) VALUES(?,'out',?,'Order dispatched',?)",(pid,qty,now()))
        db().execute("INSERT INTO status_history(order_id,status,created_at) VALUES(?,?,?)",(oid,"Order Placed",now())); stock_alert(pid); db().commit(); flash("Order created and stock reserved.","success")
    except (ValueError, TypeError):
        db().rollback(); flash("Check the order details and available stock.","danger")
    return redirect(url_for("deliveries"))


@app.post("/orders/<int:oid>/status")
@owner_required
def update_status(oid):
    status=request.form.get("status", "")
    allowed=["Order Placed","Picked Up","On the Way","Out for Delivery","Delivered","Delayed"]
    if status not in allowed or not db().execute("SELECT 1 FROM orders WHERE id=?",(oid,)).fetchone():
        flash("Choose a valid delivery status.","danger")
    else:
        db().execute("UPDATE orders SET status=?,delivered=? WHERE id=?",(status,int(status=="Delivered"),oid)); db().execute("INSERT INTO status_history(order_id,status,created_at) VALUES(?,?,?)",(oid,status,now())); db().commit(); flash("Delivery status updated.","success")
    return redirect(url_for("deliveries"))


@app.route("/partner", methods=["GET","POST"])
@login_required
def partner():
    orders=db().execute("SELECT id,customer,address FROM orders WHERE delivered=0 ORDER BY id").fetchall()
    return render_template("partner.html", orders=orders)


@app.post("/api/location")
@login_required
def save_location():
    data=request.get_json(silent=True) or {}
    try:
        oid=int(data.get("order_id")); lat=float(data.get("lat")); lng=float(data.get("lng"))
        if not (-90<=lat<=90 and -180<=lng<=180) or not db().execute("SELECT 1 FROM orders WHERE id=? AND delivered=0",(oid,)).fetchone(): raise ValueError()
        db().execute("INSERT INTO locations(order_id,lat,lng,recorded_at) VALUES(?,?,?,?)",(oid,lat,lng,now())); db().execute("UPDATE orders SET lat=?,lng=? WHERE id=?",(lat,lng,oid)); db().commit(); return jsonify(ok=True,recorded_at=now())
    except (TypeError,ValueError):
        return jsonify(ok=False,error="Select an active order and share a valid GPS position."),400


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=os.environ.get("FLASK_DEBUG") == "1")
