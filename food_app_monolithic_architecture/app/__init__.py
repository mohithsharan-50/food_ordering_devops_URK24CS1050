import os

from flask import Flask, jsonify

from . import auth, cart, delivery, orders, payments, restaurants
from .db import close_db, get_db, init_db


def create_app(config=None):
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.config.update(
        SECRET_KEY=os.getenv("SECRET_KEY", "dev-secret-change-me-in-production-32b"),
        DATABASE=os.getenv("DATABASE", "food.db"),
        DELIVERY_FEE=float(os.getenv("DELIVERY_FEE", "30")),
    )
    if config:
        app.config.update(config)

    app.teardown_appcontext(close_db)
    for module in (auth, restaurants, cart, orders, payments, delivery):
        app.register_blueprint(module.bp)

    @app.get("/")  # browser client is served by the same monolith
    def index():
        return app.send_static_file("index.html")

    @app.get("/health")  # used by Docker/Kubernetes health checks and CI smoke tests
    def health():
        get_db().execute("SELECT 1")
        return jsonify(status="ok")

    with app.app_context():
        init_db()
    return app
