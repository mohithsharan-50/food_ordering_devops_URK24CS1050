"""Feature 6: Online payment (mock gateway).

Swap `charge()` for Razorpay/Stripe SDK calls in production. We never store full card numbers.
Demo rules: card numbers ending in 0000 are declined; UPI ids must contain '@'; COD is settled on delivery.
"""
import uuid

from flask import Blueprint, g, jsonify, request

from .auth import login_required
from .db import get_db
from .orders import add_event

bp = Blueprint("payments", __name__, url_prefix="/api/payments")


def charge(method, details):
    """Returns (success, last4, failure_reason)."""
    if method == "card":
        num = "".join(ch for ch in str(details.get("card_number", "")) if ch.isdigit())
        if not 12 <= len(num) <= 19:
            return False, None, "invalid card number"
        if num.endswith("0000"):
            return False, num[-4:], "card declined"
        return True, num[-4:], None
    if method == "upi":
        if "@" not in str(details.get("upi_id", "")):
            return False, None, "invalid UPI id"
        return True, None, None
    return True, None, None  # cod


@bp.post("")
@login_required("customer")
def pay():
    d = request.get_json(silent=True) or {}
    method = d.get("method")
    if method not in ("card", "upi", "cod"):
        return jsonify(error="method must be card, upi or cod"), 400
    db = get_db()
    o = db.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (d.get("order_id"), g.user["id"])).fetchone()
    if not o:
        return jsonify(error="order not found"), 404
    if o["status"] != "PENDING_PAYMENT":
        return jsonify(error=f"order is {o['status']}, not awaiting payment"), 409

    ok, last4, reason = charge(method, d)
    txn = "TXN" + uuid.uuid4().hex[:12].upper()
    status = ("PENDING" if method == "cod" else "SUCCESS") if ok else "FAILED"
    db.execute("INSERT INTO payments(order_id,amount,method,status,transaction_id,card_last4) VALUES (?,?,?,?,?,?)",
               (o["id"], o["total"], method, status, txn, last4))
    if ok:
        add_event(db, o["id"], "PLACED")
    db.commit()
    if not ok:
        return jsonify(error=reason, status="FAILED", transaction_id=txn), 402
    return jsonify(status=status, transaction_id=txn, order_status="PLACED"), 201


@bp.get("/order/<int:order_id>")
@login_required("customer", "admin")
def payment_for_order(order_id):
    db = get_db()
    o = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if not o or (g.user["role"] != "admin" and o["user_id"] != g.user["id"]):
        return jsonify(error="not found"), 404
    return jsonify([dict(r) for r in db.execute(
        "SELECT id,amount,method,status,transaction_id,card_last4,created_at FROM payments WHERE order_id=?",
        (order_id,))])
