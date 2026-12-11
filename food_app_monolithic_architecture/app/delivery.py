"""Feature 8: Delivery management (agent assignment + delivery status)."""
from flask import Blueprint, g, jsonify, request

from .auth import login_required
from .db import get_db
from .orders import add_event

bp = Blueprint("delivery", __name__, url_prefix="/api/delivery")
AGENT_FLOW = {"ASSIGNED": ("PICKED_UP", "OUT_FOR_DELIVERY"), "PICKED_UP": ("DELIVERED", "DELIVERED")}


@bp.get("/agents")
@login_required("admin")
def agents():
    return jsonify([dict(r) for r in get_db().execute(
        """SELECT u.id, u.name, u.phone,
                  (SELECT COUNT(*) FROM deliveries d WHERE d.agent_id=u.id AND d.status<>'DELIVERED') AS active
           FROM users u WHERE u.role='delivery' ORDER BY active""")])


@bp.post("/assign/<int:order_id>")
@login_required("admin")
def assign(order_id):
    db = get_db()
    o = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if not o:
        return jsonify(error="order not found"), 404
    if o["status"] != "READY":
        return jsonify(error=f"order must be READY (is {o['status']})"), 409
    agent_id = (request.get_json(silent=True) or {}).get("agent_id")
    if agent_id is None:  # auto-assign: least busy agent
        row = db.execute(
            """SELECT u.id FROM users u WHERE u.role='delivery'
               ORDER BY (SELECT COUNT(*) FROM deliveries d WHERE d.agent_id=u.id AND d.status<>'DELIVERED') LIMIT 1""").fetchone()
        if not row:
            return jsonify(error="no delivery agents available"), 409
        agent_id = row["id"]
    elif not db.execute("SELECT 1 FROM users WHERE id=? AND role='delivery'", (agent_id,)).fetchone():
        return jsonify(error="invalid agent"), 400
    if db.execute("SELECT 1 FROM deliveries WHERE order_id=?", (order_id,)).fetchone():
        return jsonify(error="already assigned"), 409
    db.execute("INSERT INTO deliveries(order_id,agent_id,status) VALUES (?,?,'ASSIGNED')", (order_id, agent_id))
    db.commit()
    return jsonify(order_id=order_id, agent_id=agent_id, status="ASSIGNED"), 201


@bp.get("/my")
@login_required("delivery")
def my_deliveries():
    return jsonify([dict(r) for r in get_db().execute(
        """SELECT d.order_id, d.status, o.delivery_address, o.total
           FROM deliveries d JOIN orders o ON o.id=d.order_id
           WHERE d.agent_id=? AND d.status<>'DELIVERED' ORDER BY d.id""", (g.user["id"],))])


@bp.patch("/<int:order_id>/status")
@login_required("delivery")
def update_status(order_id):
    new = (request.get_json(silent=True) or {}).get("status")
    db = get_db()
    d = db.execute("SELECT * FROM deliveries WHERE order_id=? AND agent_id=?", (order_id, g.user["id"])).fetchone()
    if not d:
        return jsonify(error="not found"), 404
    step = AGENT_FLOW.get(d["status"])
    if not step or new != step[0]:
        return jsonify(error=f"allowed next status: {step[0] if step else 'none'}"), 409
    db.execute("UPDATE deliveries SET status=? WHERE id=?", (new, d["id"]))
    add_event(db, order_id, step[1])
    if new == "DELIVERED":  # cash on delivery is collected now
        db.execute("UPDATE payments SET status='SUCCESS' WHERE order_id=? AND method='cod' AND status='PENDING'",
                   (order_id,))
    db.commit()
    return jsonify(order_id=order_id, delivery_status=new, order_status=step[1])
