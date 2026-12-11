"""Restaurant Service - restaurant listing."""
from flask import Blueprint, jsonify, request

from common import create_service, get_db, require, run

SCHEMA = """
CREATE TABLE IF NOT EXISTS restaurants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    cuisine TEXT,
    address TEXT,
    rating REAL DEFAULT 0,
    is_open INTEGER DEFAULT 1
);"""
bp = Blueprint("restaurants", __name__, url_prefix="/restaurants")


@bp.get("")
def list_restaurants():
    q, cuisine = request.args.get("q", ""), request.args.get("cuisine")
    sql, params = "SELECT * FROM restaurants WHERE name LIKE ?", [f"%{q}%"]
    if cuisine:
        sql += " AND cuisine=?"
        params.append(cuisine)
    return jsonify([dict(r) for r in get_db().execute(sql + " ORDER BY rating DESC", params)])


@bp.get("/<int:rid>")
def get_restaurant(rid):
    r = get_db().execute("SELECT * FROM restaurants WHERE id=?", (rid,)).fetchone()
    return (jsonify(dict(r)), 200) if r else (jsonify(error="restaurant not found"), 404)


@bp.post("")
@require("admin")
def create():
    d, db = request.get_json(silent=True) or {}, get_db()
    if not d.get("name"):
        return jsonify(error="name required"), 400
    cur = db.execute("INSERT INTO restaurants(name,cuisine,address) VALUES (?,?,?)",
                     (d["name"], d.get("cuisine"), d.get("address")))
    db.commit()
    return jsonify(id=cur.lastrowid), 201


@bp.put("/<int:rid>")
@require("admin")
def update(rid):
    d, db = request.get_json(silent=True) or {}, get_db()
    r = db.execute("SELECT * FROM restaurants WHERE id=?", (rid,)).fetchone()
    if not r:
        return jsonify(error="restaurant not found"), 404
    db.execute("UPDATE restaurants SET name=?, cuisine=?, address=?, is_open=? WHERE id=?",
               (d.get("name", r["name"]), d.get("cuisine", r["cuisine"]), d.get("address", r["address"]),
                int(d.get("is_open", r["is_open"])), rid))
    db.commit()
    return jsonify(ok=True)


@bp.delete("/<int:rid>")
@require("admin")
def delete(rid):
    db = get_db()
    db.execute("DELETE FROM restaurants WHERE id=?", (rid,))
    db.commit()
    return "", 204


def seed(db):
    if db.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0]:
        return
    db.execute("INSERT INTO restaurants(name,cuisine,address,rating) VALUES "
               "('Spice Garden','Indian','12 Race Course Rd',4.4),('Pizza Hub','Italian','45 Avinashi Rd',4.1)")


app = create_service("restaurant-service", SCHEMA, bp, seed)

if __name__ == "__main__":
    run(app)
