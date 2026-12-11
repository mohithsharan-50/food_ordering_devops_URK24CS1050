import pytest
from app import create_app


@pytest.fixture()
def client(tmp_path):
    app = create_app({"DATABASE": str(tmp_path / "test.db"), "TESTING": True})
    return app.test_client()


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def login(c, email, pw):
    return c.post("/api/auth/login", json={"email": email, "password": pw}).get_json()["token"]


def test_health(client):
    assert client.get("/health").get_json() == {"status": "ok"}


def test_full_order_lifecycle(client):
    c = client
    # 1. account
    r = c.post("/api/auth/register", json={"name": "Mohith", "email": "m@x.com", "password": "secret1",
                                           "address": "Coimbatore"})
    assert r.status_code == 201
    user = auth(r.get_json()["token"])
    assert c.post("/api/auth/register", json={"name": "A", "email": "m@x.com", "password": "secret1"}).status_code == 409

    # 2 & 3. restaurants + menu
    rests = c.get("/api/restaurants").get_json()
    assert len(rests) == 2
    menu = c.get(f"/api/restaurants/{rests[0]['id']}/menu").get_json()
    assert menu

    # 4. cart (+ single-restaurant rule)
    assert c.post("/api/cart/items", json={"menu_item_id": menu[0]["id"], "quantity": 2}, headers=user).status_code == 201
    other = c.get(f"/api/restaurants/{rests[1]['id']}/menu").get_json()
    assert c.post("/api/cart/items", json={"menu_item_id": other[0]["id"]}, headers=user).status_code == 409

    # 5. order placement
    o = c.post("/api/orders", json={}, headers=user).get_json()
    assert o["status"] == "PENDING_PAYMENT"
    assert c.get("/api/cart", headers=user).get_json()["items"] == []

    # 6. payment (declined then success)
    bad = c.post("/api/payments", json={"order_id": o["id"], "method": "card", "card_number": "4111111111110000"}, headers=user)
    assert bad.status_code == 402
    ok = c.post("/api/payments", json={"order_id": o["id"], "method": "card", "card_number": "4111111111111111"}, headers=user)
    assert ok.status_code == 201

    # restaurant side
    admin = auth(login(c, "admin@food.local", "admin123"))
    for expected in ("CONFIRMED", "PREPARING", "READY"):
        assert c.patch(f"/api/orders/{o['id']}/status", headers=admin).get_json()["status"] == expected

    # 8. delivery
    assert c.post(f"/api/delivery/assign/{o['id']}", json={}, headers=admin).status_code == 201
    agent_tok = None
    for email in ("agent1@food.local", "agent2@food.local"):
        t = login(c, email, "agent123")
        if c.get("/api/delivery/my", headers=auth(t)).get_json():
            agent_tok = t
    agent = auth(agent_tok)
    assert c.patch(f"/api/delivery/{o['id']}/status", json={"status": "DELIVERED"}, headers=agent).status_code == 409
    assert c.patch(f"/api/delivery/{o['id']}/status", json={"status": "PICKED_UP"}, headers=agent).status_code == 200
    assert c.patch(f"/api/delivery/{o['id']}/status", json={"status": "DELIVERED"}, headers=agent).status_code == 200

    # 7. tracking
    t = c.get(f"/api/orders/{o['id']}/tracking", headers=user).get_json()
    assert t["current_status"] == "DELIVERED"
    assert [e["status"] for e in t["timeline"]] == [
        "PENDING_PAYMENT", "PLACED", "CONFIRMED", "PREPARING", "READY", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert t["delivery_agent"]["name"]


def test_authorization(client):
    assert client.get("/api/cart").status_code == 401
    r = client.post("/api/auth/register", json={"name": "A", "email": "a@x.com", "password": "secret1"})
    assert client.post("/api/restaurants", json={"name": "X"}, headers=auth(r.get_json()["token"])).status_code == 403


def test_browser_ui_is_served(client):
    r = client.get("/")
    assert r.status_code == 200 and b"Food Ordering App" in r.data
