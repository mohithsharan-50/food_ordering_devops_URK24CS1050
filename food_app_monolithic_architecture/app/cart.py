"""Feature 4: Shopping cart (one restaurant per cart)."""
from flask import Blueprint, g, jsonify, request

from .auth import login_required
from .db import get_db

bp = Blueprint("cart", __name__, url_prefix="/api/cart")


def cart_view(user_id):
    items = [dict(r) for r in get_db().execute(
        """SELECT m.id AS menu_item_id, m.name, m.price, m.restaurant_id, c.quantity,
                  ROUND(m.price * c.quantity, 2) AS line_total
           FROM cart_items c JOIN menu_items m ON m.id = c.menu_item_id
           WHERE c.user_id = ?""", (user_id,))]
    return {"items": items, "subtotal": round(sum(i["line_total"] for i in items), 2)}


@bp.get("")
@login_required("customer")
def view_cart():
    return jsonify(cart_view(g.user["id"]))


@bp.post("/items")
@login_required("customer")
def add_item():
    d = request.get_json(silent=True) or {}
    qty = d.get("quantity", 1)
    if not isinstance(qty, int) or qty < 1:
        return jsonify(error="quantity must be a positive integer"), 400
    db = get_db()
    item = db.execute("SELECT m.*, r.is_open FROM menu_items m JOIN restaurants r ON r.id=m.restaurant_id "
                      "WHERE m.id=?", (d.get("menu_item_id"),)).fetchone()
    if not item:
        return jsonify(error="menu item not found"), 404
    if not item["available"] or not item["is_open"]:
        return jsonify(error="item or restaurant unavailable"), 409
    other = db.execute("SELECT 1 FROM cart_items c JOIN menu_items m ON m.id=c.menu_item_id "
                       "WHERE c.user_id=? AND m.restaurant_id<>?", (g.user["id"], item["restaurant_id"])).fetchone()
    if other:
        return jsonify(error="cart has items from another restaurant; clear it first"), 409
    db.execute("""INSERT INTO cart_items(user_id,menu_item_id,quantity) VALUES (?,?,?)
                  ON CONFLICT(user_id,menu_item_id) DO UPDATE SET quantity = quantity + excluded.quantity""",
               (g.user["id"], item["id"], qty))
    db.commit()
    return jsonify(cart_view(g.user["id"])), 201


@bp.put("/items/<int:menu_item_id>")
@login_required("customer")
def set_quantity(menu_item_id):
    qty = (request.get_json(silent=True) or {}).get("quantity")
    if not isinstance(qty, int) or qty < 0:
        return jsonify(error="quantity must be an integer >= 0"), 400
    db = get_db()
    if qty == 0:
        db.execute("DELETE FROM cart_items WHERE user_id=? AND menu_item_id=?", (g.user["id"], menu_item_id))
    else:
        db.execute("UPDATE cart_items SET quantity=? WHERE user_id=? AND menu_item_id=?",
                   (qty, g.user["id"], menu_item_id))
    db.commit()
    return jsonify(cart_view(g.user["id"]))


@bp.delete("/items/<int:menu_item_id>")
@login_required("customer")
def remove_item(menu_item_id):
    db = get_db()
    db.execute("DELETE FROM cart_items WHERE user_id=? AND menu_item_id=?", (g.user["id"], menu_item_id))
    db.commit()
    return jsonify(cart_view(g.user["id"]))


@bp.delete("")
@login_required("customer")
def clear_cart():
    db = get_db()
    db.execute("DELETE FROM cart_items WHERE user_id=?", (g.user["id"],))
    db.commit()
    return jsonify(cart_view(g.user["id"]))
