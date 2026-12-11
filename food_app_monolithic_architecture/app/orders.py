"""Features 5 & 7: Order placement and order tracking."""
from flask import Blueprint, current_app, g, jsonify, request

from .auth import login_required
from .db import get_db

bp = Blueprint("orders", __name__, url_prefix="/api/orders")

# Restaurant-side transitions (admin). Later stages are driven by delivery agents.
ADMIN_FLOW = {"PLACED": "CONFIRMED", "CONFIRMED": "PREPARING", "PREPARING": "READY"}


def add_event(db, order_id, status):
    """Update the order's status and append to its tracking timeline."""
    db.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
    db.execute("INSERT INTO order_events(order_id,status) VALUES (?,?)", (order_id, status))


def can_view(order):
    u = g.user
    if u["role"] == "admin" or order["user_id"] == u["id"]:
        return True
    if u["role"] == "delivery":
        return get_db().execute("SELECT 1 FROM deliveries WHERE order_id=? AND agent_id=?",
                                (order["id"], u["id"])).fetchone() is not None
    return False


def load_order(order_id):
    o = get_db().execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    return o if o and can_view(o) else None


def order_dict(o):
    db = get_db()
    d = dict(o)
    d["items"] = [dict(r) for r in db.execute(
        "SELECT menu_item_id,name,price,quantity FROM order_items WHERE order_id=?", (o["id"],))]
    return d


@bp.post("")
@login_required("customer")
def place_order():
    d = request.get_json(silent=True) or {}
    address = (d.get("delivery_address") or g.user["address"] or "").strip()
    if not address:
        return jsonify(error="delivery_address required"), 400
    db = get_db()
    items = db.execute(
        """SELECT m.id, m.name, m.price, m.restaurant_id, m.available, c.quantity
           FROM cart_items c JOIN menu_items m ON m.id=c.menu_item_id WHERE c.user_id=?""",
        (g.user["id"],)).fetchall()
    if not items:
        return jsonify(error="cart is empty"), 400
    if any(not i["available"] for i in items):
        return jsonify(error="some items are no longer available"), 409
    subtotal = round(sum(i["price"] * i["quantity"] for i in items), 2)
    fee = current_app.config["DELIVERY_FEE"]
    cur = db.execute(
        "INSERT INTO orders(user_id,restaurant_id,status,subtotal,delivery_fee,total,delivery_address) "
        "VALUES (?,?,?,?,?,?,?)",
        (g.user["id"], items[0]["restaurant_id"], "PENDING_PAYMENT", subtotal, fee, round(subtotal + fee, 2), address))
    oid = cur.lastrowid
    db.executemany("INSERT INTO order_items(order_id,menu_item_id,name,price,quantity) VALUES (?,?,?,?,?)",
                   [(oid, i["id"], i["name"], i["price"], i["quantity"]) for i in items])
    db.execute("INSERT INTO order_events(order_id,status) VALUES (?,?)", (oid, "PENDING_PAYMENT"))
    db.execute("DELETE FROM cart_items WHERE user_id=?", (g.user["id"],))
    db.commit()
    return jsonify(order_dict(db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone())), 201


@bp.get("")
@login_required("customer", "admin")
def list_orders():
    db = get_db()
    if g.user["role"] == "admin":
        rows = db.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
    else:
        rows = db.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", (g.user["id"],)).fetchall()
    return jsonify([dict(r) for r in rows])


@bp.get("/<int:order_id>")
@login_required()
def get_order(order_id):
    o = load_order(order_id)
    return (jsonify(order_dict(o)), 200) if o else (jsonify(error="not found"), 404)


# ---------- Order tracking ----------
@bp.get("/<int:order_id>/tracking")
@login_required()
def track(order_id):
    o = load_order(order_id)
    if not o:
        return jsonify(error="not found"), 404
    db = get_db()
    events = [dict(r) for r in db.execute(
        "SELECT status, created_at FROM order_events WHERE order_id=? ORDER BY id", (order_id,))]
    agent = db.execute(
        "SELECT u.name, u.phone, d.status FROM deliveries d JOIN users u ON u.id=d.agent_id WHERE d.order_id=?",
        (order_id,)).fetchone()
    return jsonify(order_id=order_id, current_status=o["status"], timeline=events,
                   delivery_agent=dict(agent) if agent else None)


@bp.post("/<int:order_id>/cancel")
@login_required("customer")
def cancel(order_id):
    db = get_db()
    o = db.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (order_id, g.user["id"])).fetchone()
    if not o:
        return jsonify(error="not found"), 404
    if o["status"] not in ("PENDING_PAYMENT", "PLACED"):
        return jsonify(error=f"cannot cancel an order that is {o['status']}"), 409
    db.execute("UPDATE payments SET status='REFUNDED' WHERE order_id=? AND status='SUCCESS'", (order_id,))
    add_event(db, order_id, "CANCELLED")
    db.commit()
    return jsonify(status="CANCELLED")


# ---------- Restaurant-side status updates ----------
@bp.patch("/<int:order_id>/status")
@login_required("admin")
def advance(order_id):
    db = get_db()
    o = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if not o:
        return jsonify(error="not found"), 404
    nxt = ADMIN_FLOW.get(o["status"])
    if not nxt:
        return jsonify(error=f"no admin transition from {o['status']}"), 409
    add_event(db, order_id, nxt)
    db.commit()
    return jsonify(status=nxt)
