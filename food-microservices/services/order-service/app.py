"""Order Service - order placement, order tracking, restaurant-side status updates."""
import os

from flask import Blueprint, g, jsonify, request

from common import Downstream, call, create_service, get_db, notify, require, run

DELIVERY_FEE = float(os.getenv("DELIVERY_FEE", "30"))
SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    restaurant_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    subtotal REAL NOT NULL,
    delivery_fee REAL NOT NULL,
    total REAL NOT NULL,
    delivery_address TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    menu_item_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    price REAL NOT NULL,
    quantity INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS order_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);"""
bp = Blueprint("orders", __name__, url_prefix="/orders")
ADMIN_FLOW = {"PLACED": "CONFIRMED", "CONFIRMED": "PREPARING", "PREPARING": "READY"}
INTERNAL_STATUSES = {"PLACED", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"}


def set_status(db, order, status):
    db.execute("UPDATE orders SET status=? WHERE id=?", (status, order["id"]))
    db.execute("INSERT INTO order_events(order_id,status) VALUES (?,?)", (order["id"], status))
    db.commit()
    notify(order["user_id"], status, f"Order #{order['id']} is now {status.replace('_', ' ').lower()}")


def order_dict(o):
    d = dict(o)
    d["items"] = [dict(r) for r in get_db().execute(
        "SELECT menu_item_id,name,price,quantity FROM order_items WHERE order_id=?", (o["id"],))]
    return d


def own_order(order_id):
    o = get_db().execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    return o if o and (g.role == "admin" or o["user_id"] == g.uid) else None


# ---------- Order placement ----------
@bp.post("")
@require("customer")
def place():
    d, db = request.get_json(silent=True) or {}, get_db()
    address = (d.get("delivery_address") or "").strip()
    if not address:
        return jsonify(error="delivery_address required"), 400
    code, cart = call("cart-service", "GET", f"/cart/internal/{g.uid}")
    if code != 200:
        return jsonify(error="could not read cart"), 502
    items = cart["items"]
    if not items:
        return jsonify(error="cart is empty"), 400
    if any(not i["available"] for i in items):
        return jsonify(error="some items are no longer available"), 409
    subtotal = cart["subtotal"]
    cur = db.execute("INSERT INTO orders(user_id,restaurant_id,status,subtotal,delivery_fee,total,delivery_address) "
                     "VALUES (?,?,?,?,?,?,?)", (g.uid, items[0]["restaurant_id"], "PENDING_PAYMENT", subtotal,
                                                DELIVERY_FEE, round(subtotal + DELIVERY_FEE, 2), address))
    oid = cur.lastrowid
    db.executemany("INSERT INTO order_items(order_id,menu_item_id,name,price,quantity) VALUES (?,?,?,?,?)",
                   [(oid, i["menu_item_id"], i["name"], i["price"], i["quantity"]) for i in items])
    db.execute("INSERT INTO order_events(order_id,status) VALUES (?,?)", (oid, "PENDING_PAYMENT"))
    db.commit()
    try:
        call("cart-service", "DELETE", f"/cart/internal/{g.uid}")
    except Downstream:
        pass  # order is saved; a stale cart is harmless and can be cleared by the user
    notify(g.uid, "PENDING_PAYMENT", f"Order #{oid} created. Complete payment to confirm it.")
    return jsonify(order_dict(db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone())), 201


@bp.get("")
@require("customer", "admin")
def list_orders():
    db = get_db()
    if g.role == "admin":
        rows = db.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
    else:
        rows = db.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", (g.uid,)).fetchall()
    return jsonify([dict(r) for r in rows])


@bp.get("/<int:order_id>")
@require("customer", "admin")
def get_order(order_id):
    o = own_order(order_id)
    return (jsonify(order_dict(o)), 200) if o else (jsonify(error="order not found"), 404)


# ---------- Order tracking ----------
@bp.get("/<int:order_id>/tracking")
@require("customer", "admin")
def tracking(order_id):
    o = own_order(order_id)
    if not o:
        return jsonify(error="order not found"), 404
    events = [dict(r) for r in get_db().execute(
        "SELECT status, created_at FROM order_events WHERE order_id=? ORDER BY id", (order_id,))]
    agent = None
    try:
        code, d = call("delivery-service", "GET", f"/delivery/internal/order/{order_id}")
        agent = d if code == 200 else None
    except Downstream:
        pass  # tracking still works if delivery-service is down (graceful degradation)
    return jsonify(order_id=order_id, current_status=o["status"], timeline=events, delivery_agent=agent)


@bp.post("/<int:order_id>/cancel")
@require("customer")
def cancel(order_id):
    o = own_order(order_id)
    if not o:
        return jsonify(error="order not found"), 404
    if o["status"] not in ("PENDING_PAYMENT", "PLACED"):
        return jsonify(error=f"cannot cancel an order that is {o['status']}"), 409
    call("payment-service", "POST", "/payments/internal/refund", json={"order_id": order_id})
    set_status(get_db(), o, "CANCELLED")
    return jsonify(status="CANCELLED")


# ---------- Restaurant-side status updates ----------
@bp.patch("/<int:order_id>/status")
@require("admin")
def advance(order_id):
    db = get_db()
    o = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if not o:
        return jsonify(error="order not found"), 404
    nxt = ADMIN_FLOW.get(o["status"])
    if not nxt:
        return jsonify(error=f"no admin transition from {o['status']}"), 409
    set_status(db, o, nxt)
    return jsonify(status=nxt)


# ---------- Internal endpoints (payment-service, delivery-service) ----------
@bp.get("/internal/<int:order_id>")
def internal_get(order_id):
    o = get_db().execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    return (jsonify(dict(o)), 200) if o else (jsonify(error="order not found"), 404)


@bp.post("/internal/<int:order_id>/status")
def internal_status(order_id):
    status = (request.get_json(silent=True) or {}).get("status")
    db = get_db()
    o = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if not o:
        return jsonify(error="order not found"), 404
    if status not in INTERNAL_STATUSES:
        return jsonify(error="invalid status"), 400
    set_status(db, o, status)
    return jsonify(status=status)


app = create_service("order-service", SCHEMA, bp)

if __name__ == "__main__":
    run(app)
