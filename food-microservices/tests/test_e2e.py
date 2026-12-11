"""End-to-end test through the API gateway. Start the stack first (python run_local.py)."""
import os

import pytest
import requests

BASE = os.getenv("BASE_URL", "http://localhost:8000")


def api(method, path, token=None, **kw):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    headers.update(kw.pop("headers", {}))
    return requests.request(method, BASE + "/api" + path, headers=headers, timeout=10, **kw)


def login(email, pw):
    return api("POST", "/auth/login", json={"email": email, "password": pw}).json()["token"]


@pytest.fixture(scope="module", autouse=True)
def stack_up():
    try:
        r = requests.get(BASE + "/health/all", timeout=3)
    except requests.RequestException:
        pytest.skip("stack is not running")
    assert r.status_code == 200, r.text


def test_gateway_security():
    assert api("GET", "/cart").status_code == 401
    assert api("GET", "/orders/internal/1").status_code == 404           # internal endpoints are not exposed
    assert api("GET", "/auth/internal/agents").status_code == 404
    spoof = api("GET", "/cart", headers={"X-User-Id": "1", "X-User-Role": "admin"})
    assert spoof.status_code == 401                                       # identity headers from clients are ignored


def test_full_order_lifecycle():
    email = f"user{os.getpid()}@x.com"
    r = api("POST", "/auth/register", json={"name": "Mohith", "email": email, "password": "secret1"})
    assert r.status_code == 201
    user = r.json()["token"]
    assert api("POST", "/auth/register", json={"name": "A", "email": email, "password": "secret1"}).status_code == 409

    rests = api("GET", "/restaurants").json()
    assert len(rests) >= 2
    menu = api("GET", "/menu", params={"restaurant_id": rests[0]["id"]}).json()
    other = api("GET", "/menu", params={"restaurant_id": rests[1]["id"]}).json()

    assert api("POST", "/cart/items", user, json={"menu_item_id": menu[0]["id"], "quantity": 2}).status_code == 201
    assert api("POST", "/cart/items", user, json={"menu_item_id": other[0]["id"]}).status_code == 409
    cart = api("GET", "/cart", user).json()
    assert cart["subtotal"] == pytest.approx(menu[0]["price"] * 2)

    order = api("POST", "/orders", user, json={"delivery_address": "Coimbatore"}).json()
    assert order["status"] == "PENDING_PAYMENT"
    assert api("GET", "/cart", user).json()["items"] == []

    bad = api("POST", "/payments", user, json={"order_id": order["id"], "method": "card", "card_number": "4111111111110000"})
    assert bad.status_code == 402
    good = api("POST", "/payments", user, json={"order_id": order["id"], "method": "upi", "upi_id": "me@upi"})
    assert good.status_code == 201 and good.json()["order_status"] == "PLACED"

    admin = login("admin@food.local", "admin123")
    for expected in ("CONFIRMED", "PREPARING", "READY"):
        assert api("PATCH", f"/orders/{order['id']}/status", admin).json()["status"] == expected
    assert api("POST", f"/delivery/assign/{order['id']}", admin, json={}).status_code == 201

    agent = None
    for e in ("agent1@food.local", "agent2@food.local"):
        t = login(e, "agent123")
        if any(d["order_id"] == order["id"] for d in api("GET", "/delivery/my", t).json()):
            agent = t
    assert agent
    assert api("PATCH", f"/delivery/{order['id']}/status", agent, json={"status": "DELIVERED"}).status_code == 409
    assert api("PATCH", f"/delivery/{order['id']}/status", agent, json={"status": "PICKED_UP"}).status_code == 200
    assert api("PATCH", f"/delivery/{order['id']}/status", agent, json={"status": "DELIVERED"}).status_code == 200

    t = api("GET", f"/orders/{order['id']}/tracking", user).json()
    assert t["current_status"] == "DELIVERED"
    assert [e["status"] for e in t["timeline"]] == ["PENDING_PAYMENT", "PLACED", "CONFIRMED", "PREPARING",
                                                    "READY", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert t["delivery_agent"]["name"]
    events = {n["event"] for n in api("GET", "/notifications", user).json()}
    assert {"PAYMENT_SUCCESS", "PAYMENT_FAILED", "AGENT_ASSIGNED", "DELIVERED"} <= events


def test_customer_cannot_use_admin_routes():
    t = api("POST", "/auth/register", json={"name": "B", "email": f"b{os.getpid()}@x.com", "password": "secret1"}).json()["token"]
    assert api("POST", "/restaurants", t, json={"name": "X"}).status_code == 403
    assert api("PATCH", "/orders/1/status", t).status_code == 403
