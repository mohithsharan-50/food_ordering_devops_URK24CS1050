"""Cart Service - one shopping cart per user (single restaurant per cart)."""
from flask import Blueprint, g, jsonify, request

from common import call, create_service, get_db, require, run

SCHEMA = """
CREATE TABLE IF NOT EXISTS cart_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    menu_item_id INTEGER NOT NULL,
    restaurant_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    UNIQUE (user_id, menu_item_id)
);"""
bp = Blueprint("cart", __name__, url_prefix="/cart")


def cart_view(user_id):
    """Cart rows live here; names/prices are fetched live from the menu service."""
    rows = get_db().execute("SELECT * FROM cart_items WHERE user_id=?", (user_id,)).fetchall()
    if not rows:
        return {"items": [], "subtotal": 0}
    code, menu = call("menu-service", "POST", "/menu/internal/lookup", json={"ids": [r["menu_item_id"] for r in rows]})
    by_id = {m["id"]: m for m in menu} if code == 200 else {}
    items = []
    for r in rows:
        m = by_id.get(r["menu_item_id"])
        if not m:
            continue
        items.append({"menu_item_id": m["id"], "name": m["name"], "price": m["price"], "restaurant_id": r["restaurant_id"],
                      "quantity": r["quantity"], "available": bool(m["available"]),
                      "line_total": round(m["price"] * r["quantity"], 2)})
    return {"items": items, "subtotal": round(sum(i["line_total"] for i in items), 2)}


@bp.get("")
@require("customer")
def view():
    return jsonify(cart_view(g.uid))


@bp.post("/items")
@require("customer")
def add_item():
    d, db = request.get_json(silent=True) or {}, get_db()
    qty = d.get("quantity", 1)
    if not isinstance(qty, int) or qty < 1:
        return jsonify(error="quantity must be a positive integer"), 400
    code, item = call("menu-service", "GET", f"/menu/{d.get('menu_item_id')}")
    if code != 200:
        return jsonify(error="menu item not found"), 404
    code, rest = call("restaurant-service", "GET", f"/restaurants/{item['restaurant_id']}")
    if code != 200 or not item["available"] or not rest["is_open"]:
        return jsonify(error="item or restaurant unavailable"), 409
    other = db.execute("SELECT 1 FROM cart_items WHERE user_id=? AND restaurant_id<>?",
                       (g.uid, item["restaurant_id"])).fetchone()
    if other:
        return jsonify(error="cart has items from another restaurant; clear it first"), 409
    db.execute("""INSERT INTO cart_items(user_id,menu_item_id,restaurant_id,quantity) VALUES (?,?,?,?)
                  ON CONFLICT(user_id,menu_item_id) DO UPDATE SET quantity = quantity + excluded.quantity""",
               (g.uid, item["id"], item["restaurant_id"], qty))
    db.commit()
    return jsonify(cart_view(g.uid)), 201


@bp.put("/items/<int:item_id>")
@require("customer")
def set_quantity(item_id):
    qty, db = (request.get_json(silent=True) or {}).get("quantity"), get_db()
    if not isinstance(qty, int) or qty < 0:
        return jsonify(error="quantity must be an integer >= 0"), 400
    if qty == 0:
        db.execute("DELETE FROM cart_items WHERE user_id=? AND menu_item_id=?", (g.uid, item_id))
    else:
        db.execute("UPDATE cart_items SET quantity=? WHERE user_id=? AND menu_item_id=?", (qty, g.uid, item_id))
    db.commit()
    return jsonify(cart_view(g.uid))


@bp.delete("/items/<int:item_id>")
@require("customer")
def remove_item(item_id):
    db = get_db()
    db.execute("DELETE FROM cart_items WHERE user_id=? AND menu_item_id=?", (g.uid, item_id))
    db.commit()
    return jsonify(cart_view(g.uid))


@bp.delete("")
@require("customer")
def clear():
    db = get_db()
    db.execute("DELETE FROM cart_items WHERE user_id=?", (g.uid,))
    db.commit()
    return jsonify(cart_view(g.uid))


@bp.get("/internal/<int:user_id>")  # used by order-service at checkout
def internal_get(user_id):
    return jsonify(cart_view(user_id))


@bp.delete("/internal/<int:user_id>")
def internal_clear(user_id):
    db = get_db()
    db.execute("DELETE FROM cart_items WHERE user_id=?", (user_id,))
    db.commit()
    return "", 204


app = create_service("cart-service", SCHEMA, bp)

if __name__ == "__main__":
    run(app)
