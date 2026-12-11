"""Small helper module. Every service carries its own copy so services share no code at deploy time."""
import functools
import os
import sqlite3

import requests
from flask import Flask, current_app, g, jsonify, request


class Downstream(Exception):
    """Raised when another service cannot be reached."""
    def __init__(self, service):
        super().__init__(service)
        self.service = service


PORTS = {"user-service": 5001, "restaurant-service": 5002, "menu-service": 5003, "cart-service": 5004,
         "order-service": 5005, "payment-service": 5006, "delivery-service": 5007,
         "notification-service": 5008, "gateway": 8000}


def service_url(name):
    # Each service runs locally on its own port; override with e.g. MENU_SERVICE_URL.
    return os.getenv(name.upper().replace("-", "_") + "_URL", f"http://127.0.0.1:{PORTS[name]}")


def call(service, method, path, json=None, params=None):
    """Synchronous service-to-service HTTP call -> (status_code, body)."""
    try:
        r = requests.request(method, service_url(service) + path, json=json, params=params, timeout=5)
    except requests.RequestException:
        raise Downstream(service)
    try:
        body = r.json() if r.content else {}
    except ValueError:
        body = {}
    return r.status_code, body


def notify(user_id, event, message):
    """Fire-and-forget alert to the notification service; never breaks the caller."""
    try:
        call("notification-service", "POST", "/notifications/internal",
             json={"user_id": user_id, "event": event, "message": message})
    except Downstream:
        pass


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def require(*roles):
    """Trust the identity headers set by the API gateway (services are not exposed publicly)."""
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            uid, role = request.headers.get("X-User-Id"), request.headers.get("X-User-Role")
            if not uid:
                return jsonify(error="unauthenticated: call this through the API gateway"), 401
            if roles and role not in roles:
                return jsonify(error="forbidden"), 403
            g.uid, g.role = int(uid), role
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def create_service(name, schema, blueprint, seed=None):
    app = Flask(name)
    data_dir = os.getenv("DATA_DIR", ".")
    app.config["DATABASE"] = os.getenv("DATABASE", os.path.join(data_dir, f"{name}.db"))
    app.teardown_appcontext(close_db)
    app.register_blueprint(blueprint)

    @app.get("/health")
    def health():
        get_db().execute("SELECT 1")
        return jsonify(status="ok", service=name)

    @app.errorhandler(Downstream)
    def downstream(e):
        return jsonify(error=f"{e.service} is unavailable"), 503

    with app.app_context():
        db = get_db()
        db.executescript(schema)
        if seed:
            seed(db)
        db.commit()
    return app


def run(app):
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", PORTS[app.name])))
