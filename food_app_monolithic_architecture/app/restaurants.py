"""Features 2 & 3: Restaurant listing and food menus."""
from flask import Blueprint, jsonify, request

from .auth import login_required
from .db import get_db

bp = Blueprint("restaurants", __name__, url_prefix="/api")


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


# ---------- Restaurant listing ----------
@bp.get("/restaurants")
def list_restaurants():
    q, cuisine = request.args.get("q", ""), request.args.get("cuisine")
    sql, params = "SELECT * FROM restaurants WHERE name LIKE ?", [f"%{q}%"]
    if cuisine:
        sql += " AND cuisine = ?"
        params.append(cuisine)
    return jsonify(rows(get_db().execute(sql + " ORDER BY rating DESC", params)))


@bp.get("/restaurants/<int:rid>")
def get_restaurant(rid):
    r = get_db().execute("SELECT * FROM restaurants WHERE id=?", (rid,)).fetchone()
    return (jsonify(dict(r)), 200) if r else (jsonify(error="not found"), 404)


@bp.post("/restaurants")
@login_required("admin")
def create_restaurant():
    d = request.get_json(silent=True) or {}
    if not d.get("name"):
        return jsonify(error="name required"), 400
    db = get_db()
    cur = db.execute("INSERT INTO restaurants(name,cuisine,address) VALUES (?,?,?)",
                     (d["name"], d.get("cuisine"), d.get("address")))
    db.commit()
    return jsonify(id=cur.lastrowid), 201


@bp.put("/restaurants/<int:rid>")
@login_required("admin")
def update_restaurant(rid):
    d = request.get_json(silent=True) or {}
    db = get_db()
    r = db.execute("SELECT * FROM restaurants WHERE id=?", (rid,)).fetchone()
    if not r:
        return jsonify(error="not found"), 404
    db.execute("UPDATE restaurants SET name=?, cuisine=?, address=?, is_open=? WHERE id=?",
               (d.get("name", r["name"]), d.get("cuisine", r["cuisine"]),
                d.get("address", r["address"]), int(d.get("is_open", r["is_open"])), rid))
    db.commit()
    return jsonify(ok=True)


@bp.delete("/restaurants/<int:rid>")
@login_required("admin")
def delete_restaurant(rid):
    db = get_db()
    db.execute("DELETE FROM restaurants WHERE id=?", (rid,))
    db.commit()
    return "", 204


# ---------- Food menus ----------
@bp.get("/restaurants/<int:rid>/menu")
def get_menu(rid):
    return jsonify(rows(get_db().execute(
        "SELECT * FROM menu_items WHERE restaurant_id=? ORDER BY name", (rid,))))


@bp.post("/restaurants/<int:rid>/menu")
@login_required("admin")
def add_menu_item(rid):
    d = request.get_json(silent=True) or {}
    try:
        price = float(d["price"])
        assert price >= 0 and d.get("name")
    except (KeyError, ValueError, AssertionError):
        return jsonify(error="name and non-negative price required"), 400
    db = get_db()
    if not db.execute("SELECT 1 FROM restaurants WHERE id=?", (rid,)).fetchone():
        return jsonify(error="restaurant not found"), 404
    cur = db.execute("INSERT INTO menu_items(restaurant_id,name,description,price) VALUES (?,?,?,?)",
                     (rid, d["name"], d.get("description"), price))
    db.commit()
    return jsonify(id=cur.lastrowid), 201


@bp.put("/menu/<int:item_id>")
@login_required("admin")
def update_menu_item(item_id):
    d = request.get_json(silent=True) or {}
    db = get_db()
    m = db.execute("SELECT * FROM menu_items WHERE id=?", (item_id,)).fetchone()
    if not m:
        return jsonify(error="not found"), 404
    db.execute("UPDATE menu_items SET name=?, description=?, price=?, available=? WHERE id=?",
               (d.get("name", m["name"]), d.get("description", m["description"]),
                d.get("price", m["price"]), int(d.get("available", m["available"])), item_id))
    db.commit()
    return jsonify(ok=True)


@bp.delete("/menu/<int:item_id>")
@login_required("admin")
def delete_menu_item(item_id):
    db = get_db()
    db.execute("DELETE FROM menu_items WHERE id=?", (item_id,))
    db.commit()
    return "", 204
