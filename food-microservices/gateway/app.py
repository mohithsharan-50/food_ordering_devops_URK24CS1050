"""API Gateway - the single public entry point.

Verifies the JWT, forwards identity to services via X-User-* headers, routes by first path segment,
and refuses to expose any "internal" endpoint.
"""
import os

import jwt
import requests
from flask import Flask, Response, jsonify, request

app = Flask(__name__, static_folder="static", static_url_path="/static")
SECRET = os.getenv("SECRET_KEY", "dev-secret-change-me-in-production-32b")
ROUTES = {"auth": "user-service", "restaurants": "restaurant-service", "menu": "menu-service",
          "cart": "cart-service", "orders": "order-service", "payments": "payment-service",
          "delivery": "delivery-service", "notifications": "notification-service"}


PORTS = {"user-service": 5001, "restaurant-service": 5002, "menu-service": 5003, "cart-service": 5004,
         "order-service": 5005, "payment-service": 5006, "delivery-service": 5007,
         "notification-service": 5008, "gateway": 8000}


def base_url(service):
    return os.getenv(service.upper().replace("-", "_") + "_URL", f"http://127.0.0.1:{PORTS[service]}")


def is_public(method, segs):
    if segs[0] == "auth":
        return method == "POST" and len(segs) == 2 and segs[1] in ("register", "login")
    return method == "GET" and segs[0] in ("restaurants", "menu")


@app.route("/api/<path:path>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def proxy(path):
    segs = [s for s in path.split("/") if s]
    if not segs or segs[0] not in ROUTES or "internal" in segs:
        return jsonify(error="not found"), 404
    headers = {"Content-Type": request.headers.get("Content-Type", "application/json")}  # client X-User-* is dropped
    if not is_public(request.method, segs):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return jsonify(error="missing bearer token"), 401
        try:
            claims = jwt.decode(auth[7:], SECRET, algorithms=["HS256"])
        except jwt.PyJWTError:
            return jsonify(error="invalid or expired token"), 401
        headers["X-User-Id"], headers["X-User-Role"] = claims["sub"], claims["role"]
    service = ROUTES[segs[0]]
    try:
        r = requests.request(request.method, f"{base_url(service)}/{'/'.join(segs)}", params=request.args,
                             data=request.get_data(), headers=headers, timeout=10)
    except requests.RequestException:
        return jsonify(error=f"{service} is unavailable"), 503
    return Response(r.content, r.status_code, content_type=r.headers.get("Content-Type", "application/json"))


@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/health")
def health():
    return jsonify(status="ok", service="api-gateway")


@app.get("/health/all")
def health_all():
    result = {}
    for service in ROUTES.values():
        try:
            result[service] = requests.get(base_url(service) + "/health", timeout=2).status_code == 200
        except requests.RequestException:
            result[service] = False
    return jsonify(result), (200 if all(result.values()) else 503)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "8000")))
