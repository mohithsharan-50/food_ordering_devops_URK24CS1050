"""Payment Service - online payment (mock gateway).

Swap charge() for Razorpay/Stripe in production. Full card numbers are never stored.
Demo rules: card numbers ending in 0000 are declined; UPI ids must contain '@'; COD is settled on delivery.
"""
import uuid

from flask import Blueprint, g, jsonify, request

from common import Downstream, call, create_service, get_db, notify, require, run

SCHEMA = """
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    method TEXT NOT NULL,              -- card | upi | cod
    status TEXT NOT NULL,              -- SUCCESS | FAILED | PENDING | REFUNDED | REFUND_PENDING
    transaction_id TEXT,
    card_last4 TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);"""
bp = Blueprint("payments", __name__, url_prefix="/payments")


def charge(method, details):
    if method == "card":
        num = "".join(c for c in str(details.get("card_number", "")) if c.isdigit())
        if not 12 <= len(num) <= 19:
            return False, None, "invalid card number"
        if num.endswith("0000"):
            return False, num[-4:], "card declined"
        return True, num[-4:], None
    if method == "upi":
        if "@" not in str(details.get("upi_id", "")):
            return False, None, "invalid UPI id"
    return True, None, None


@bp.post("")
@require("customer")
def pay():
    d, db = request.get_json(silent=True) or {}, get_db()
    method = d.get("method")
    if method not in ("card", "upi", "cod"):
        return jsonify(error="method must be card, upi or cod"), 400
    code, order = call("order-service", "GET", f"/orders/internal/{d.get('order_id')}")
    if code != 200 or order["user_id"] != g.uid:
        return jsonify(error="order not found"), 404
    if order["status"] != "PENDING_PAYMENT":
        return jsonify(error=f"order is {order['status']}, not awaiting payment"), 409

    ok, last4, reason = charge(method, d)
    txn = "TXN" + uuid.uuid4().hex[:12].upper()
    status = ("PENDING" if method == "cod" else "SUCCESS") if ok else "FAILED"
    cur = db.execute("INSERT INTO payments(order_id,user_id,amount,method,status,transaction_id,card_last4) "
                     "VALUES (?,?,?,?,?,?,?)", (order["id"], g.uid, order["total"], method, status, txn, last4))
    db.commit()
    if not ok:
        notify(g.uid, "PAYMENT_FAILED", f"Payment for order #{order['id']} failed: {reason}")
        return jsonify(error=reason, status="FAILED", transaction_id=txn), 402

    try:
        code, _ = call("order-service", "POST", f"/orders/internal/{order['id']}/status", json={"status": "PLACED"})
    except Downstream:
        code = 503
    if code != 200:
        # No distributed transaction across services: flag for refund instead of risking a double charge.
        # Production systems solve this with a saga or the outbox pattern.
        db.execute("UPDATE payments SET status='REFUND_PENDING' WHERE id=?", (cur.lastrowid,))
        db.commit()
        return jsonify(error="payment captured but the order could not be updated; it will be refunded"), 502
    notify(g.uid, "PAYMENT_SUCCESS", f"Payment of {order['total']:.2f} received for order #{order['id']}")
    return jsonify(status=status, transaction_id=txn, order_status="PLACED"), 201


@bp.get("/order/<int:order_id>")
@require("customer", "admin")
def for_order(order_id):
    sql = "SELECT id,order_id,amount,method,status,transaction_id,card_last4,created_at FROM payments WHERE order_id=?"
    params = [order_id]
    if g.role != "admin":
        sql += " AND user_id=?"
        params.append(g.uid)
    return jsonify([dict(r) for r in get_db().execute(sql, params)])


@bp.post("/internal/refund")
def refund():
    db = get_db()
    db.execute("UPDATE payments SET status='REFUNDED' WHERE order_id=? AND status IN ('SUCCESS','PENDING')",
               ((request.get_json(silent=True) or {}).get("order_id"),))
    db.commit()
    return jsonify(ok=True)


@bp.post("/internal/settle-cod")
def settle_cod():
    db = get_db()
    db.execute("UPDATE payments SET status='SUCCESS' WHERE order_id=? AND method='cod' AND status='PENDING'",
               ((request.get_json(silent=True) or {}).get("order_id"),))
    db.commit()
    return jsonify(ok=True)


app = create_service("payment-service", SCHEMA, bp)

if __name__ == "__main__":
    run(app)
