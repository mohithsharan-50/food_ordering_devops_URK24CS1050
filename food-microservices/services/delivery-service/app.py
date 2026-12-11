"""Delivery Service - delivery partner assignment and delivery status."""
from flask import Blueprint, g, jsonify, request

from common import Downstream, call, create_service, get_db, notify, require, run

SCHEMA = """
CREATE TABLE IF NOT EXISTS deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,             -- the customer, kept for notifications
    agent_id INTEGER NOT NULL,
    agent_name TEXT, agent_phone TEXT,    -- snapshot, so no call to user-service is needed later
    address TEXT, total REAL,
    status TEXT NOT NULL,                 -- ASSIGNED | PICKED_UP | DELIVERED
    assigned_at TEXT DEFAULT CURRENT_TIMESTAMP
);"""
bp = Blueprint("delivery", __name__, url_prefix="/delivery")
AGENT_FLOW = {"ASSIGNED": ("PICKED_UP", "OUT_FOR_DELIVERY"), "PICKED_UP": ("DELIVERED", "DELIVERED")}


def busy_counts():
    rows = get_db().execute("SELECT agent_id, COUNT(*) n FROM deliveries WHERE status<>'DELIVERED' GROUP BY agent_id")
    return {r["agent_id"]: r["n"] for r in rows}


@bp.get("/agents")
@require("admin")
def agents():
    code, agents = call("user-service", "GET", "/auth/internal/agents")
    busy = busy_counts()
    return jsonify([{**a, "active": busy.get(a["id"], 0)} for a in (agents if code == 200 else [])])


@bp.post("/assign/<int:order_id>")
@require("admin")
def assign(order_id):
    db = get_db()
    code, order = call("order-service", "GET", f"/orders/internal/{order_id}")
    if code != 200:
        return jsonify(error="order not found"), 404
    if order["status"] != "READY":
        return jsonify(error=f"order must be READY (is {order['status']})"), 409
    if db.execute("SELECT 1 FROM deliveries WHERE order_id=?", (order_id,)).fetchone():
        return jsonify(error="already assigned"), 409
    code, agents = call("user-service", "GET", "/auth/internal/agents")
    if code != 200 or not agents:
        return jsonify(error="no delivery agents available"), 409
    wanted = (request.get_json(silent=True) or {}).get("agent_id")
    if wanted is not None:
        agents = [a for a in agents if a["id"] == wanted]
        if not agents:
            return jsonify(error="invalid agent"), 400
    busy = busy_counts()
    agent = min(agents, key=lambda a: busy.get(a["id"], 0))  # least busy agent
    db.execute("INSERT INTO deliveries(order_id,user_id,agent_id,agent_name,agent_phone,address,total,status) "
               "VALUES (?,?,?,?,?,?,?,'ASSIGNED')", (order_id, order["user_id"], agent["id"], agent["name"],
                                                    agent["phone"], order["delivery_address"], order["total"]))
    db.commit()
    notify(order["user_id"], "AGENT_ASSIGNED", f"{agent['name']} will deliver order #{order_id}")
    return jsonify(order_id=order_id, agent_id=agent["id"], status="ASSIGNED"), 201


@bp.get("/my")
@require("delivery")
def my():
    rows = get_db().execute("SELECT order_id, status, address AS delivery_address, total FROM deliveries "
                            "WHERE agent_id=? AND status<>'DELIVERED' ORDER BY id", (g.uid,))
    return jsonify([dict(r) for r in rows])


@bp.patch("/<int:order_id>/status")
@require("delivery")
def update_status(order_id):
    new, db = (request.get_json(silent=True) or {}).get("status"), get_db()
    d = db.execute("SELECT * FROM deliveries WHERE order_id=? AND agent_id=?", (order_id, g.uid)).fetchone()
    if not d:
        return jsonify(error="delivery not found"), 404
    step = AGENT_FLOW.get(d["status"])
    if not step or new != step[0]:
        return jsonify(error=f"allowed next status: {step[0] if step else 'none'}"), 409
    code, _ = call("order-service", "POST", f"/orders/internal/{order_id}/status", json={"status": step[1]})
    if code != 200:
        return jsonify(error="could not update the order"), 502
    db.execute("UPDATE deliveries SET status=? WHERE id=?", (new, d["id"]))
    db.commit()
    if new == "DELIVERED":
        try:  # cash on delivery is collected now
            call("payment-service", "POST", "/payments/internal/settle-cod", json={"order_id": order_id})
        except Downstream:
            pass
    return jsonify(order_id=order_id, delivery_status=new, order_status=step[1])


@bp.get("/internal/order/<int:order_id>")  # used by order-service for tracking
def internal_for_order(order_id):
    d = get_db().execute("SELECT agent_name AS name, agent_phone AS phone, status FROM deliveries WHERE order_id=?",
                         (order_id,)).fetchone()
    return (jsonify(dict(d)), 200) if d else (jsonify(error="not assigned"), 404)


app = create_service("delivery-service", SCHEMA, bp)

if __name__ == "__main__":
    run(app)
