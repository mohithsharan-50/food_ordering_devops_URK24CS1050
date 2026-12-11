"""Notification Service - alerts for order, payment and delivery events.

Here alerts are stored and logged. Replace send() with SMS/e-mail/push (SNS, Twilio, FCM...) in production.
"""
from flask import Blueprint, g, jsonify, request

from common import create_service, get_db, require, run

SCHEMA = """
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    event TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);"""
bp = Blueprint("notifications", __name__, url_prefix="/notifications")


def send(user_id, message):
    print(f"[ALERT -> user {user_id}] {message}", flush=True)


@bp.post("/internal")
def receive():
    d, db = request.get_json(silent=True) or {}, get_db()
    if not d.get("user_id") or not d.get("message"):
        return jsonify(error="user_id and message required"), 400
    db.execute("INSERT INTO notifications(user_id,event,message) VALUES (?,?,?)",
               (d["user_id"], d.get("event", "INFO"), d["message"]))
    db.commit()
    send(d["user_id"], d["message"])
    return jsonify(ok=True), 201


@bp.get("")
@require()
def mine():
    rows = get_db().execute("SELECT id,event,message,created_at FROM notifications WHERE user_id=? ORDER BY id DESC "
                            "LIMIT 50", (g.uid,))
    return jsonify([dict(r) for r in rows])


app = create_service("notification-service", SCHEMA, bp)

if __name__ == "__main__":
    run(app)
