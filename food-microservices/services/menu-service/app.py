"""Menu Service - food items for each restaurant."""
from flask import Blueprint, jsonify, request

from common import call, create_service, get_db, require, run

SCHEMA = """
CREATE TABLE IF NOT EXISTS menu_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    restaurant_id INTEGER NOT NULL,          -- id owned by restaurant-service (no cross-DB foreign key)
    name TEXT NOT NULL,
    description TEXT,
    price REAL NOT NULL CHECK (price >= 0),
    available INTEGER DEFAULT 1
);"""
bp = Blueprint("menu", __name__, url_prefix="/menu")


@bp.get("")
def list_items():
    rid = request.args.get("restaurant_id", type=int)
    sql, params = "SELECT * FROM menu_items", []
    if rid:
        sql += " WHERE restaurant_id=?"
        params.append(rid)
    return jsonify([dict(r) for r in get_db().execute(sql + " ORDER BY name", params)])


@bp.get("/<int:item_id>")
def get_item(item_id):
    m = get_db().execute("SELECT * FROM menu_items WHERE id=?", (item_id,)).fetchone()
    return (jsonify(dict(m)), 200) if m else (jsonify(error="menu item not found"), 404)


@bp.post("")
@require("admin")
def create():
    d, db = request.get_json(silent=True) or {}, get_db()
    try:
        price, rid = float(d["price"]), int(d["restaurant_id"])
        assert price >= 0 and d.get("name")
    except (KeyError, ValueError, AssertionError):
        return jsonify(error="restaurant_id, name and non-negative price required"), 400
    code, _ = call("restaurant-service", "GET", f"/restaurants/{rid}")
    if code != 200:
        return jsonify(error="restaurant not found"), 404
    cur = db.execute("INSERT INTO menu_items(restaurant_id,name,description,price) VALUES (?,?,?,?)",
                     (rid, d["name"], d.get("description"), price))
    db.commit()
    return jsonify(id=cur.lastrowid), 201


@bp.put("/<int:item_id>")
@require("admin")
def update(item_id):
    d, db = request.get_json(silent=True) or {}, get_db()
    m = db.execute("SELECT * FROM menu_items WHERE id=?", (item_id,)).fetchone()
    if not m:
        return jsonify(error="menu item not found"), 404
    db.execute("UPDATE menu_items SET name=?, description=?, price=?, available=? WHERE id=?",
               (d.get("name", m["name"]), d.get("description", m["description"]), d.get("price", m["price"]),
                int(d.get("available", m["available"])), item_id))
    db.commit()
    return jsonify(ok=True)


@bp.delete("/<int:item_id>")
@require("admin")
def delete(item_id):
    db = get_db()
    db.execute("DELETE FROM menu_items WHERE id=?", (item_id,))
    db.commit()
    return "", 204


@bp.post("/internal/lookup")  # used by cart-service
def lookup():
    ids = [int(i) for i in (request.get_json(silent=True) or {}).get("ids", [])]
    if not ids:
        return jsonify([])
    marks = ",".join("?" * len(ids))
    return jsonify([dict(r) for r in get_db().execute(f"SELECT * FROM menu_items WHERE id IN ({marks})", ids)])


def seed(db):
    if db.execute("SELECT COUNT(*) FROM menu_items").fetchone()[0]:
        return
    db.executemany("INSERT INTO menu_items(restaurant_id,name,description,price) VALUES (?,?,?,?)", [
        (1, "Paneer Butter Masala", "Creamy tomato gravy", 220), (1, "Veg Biryani", "Basmati rice with veggies", 180),
        (1, "Butter Naan", "Soft tandoori bread", 40), (2, "Margherita Pizza", "Classic cheese pizza", 250),
        (2, "Garlic Bread", "Toasted with butter", 120)])


app = create_service("menu-service", SCHEMA, bp, seed)

if __name__ == "__main__":
    run(app)
