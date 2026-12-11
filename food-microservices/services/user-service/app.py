"""User Service - accounts, login, JWT issuing."""
import datetime
import os
import re

import jwt
from flask import Blueprint, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from common import create_service, get_db, require, run

SECRET = os.getenv("SECRET_KEY", "dev-secret-change-me-in-production-32b")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    phone TEXT,
    address TEXT,
    role TEXT NOT NULL DEFAULT 'customer',   -- customer | admin | delivery
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);"""
bp = Blueprint("auth", __name__, url_prefix="/auth")


def token_for(u):
    exp = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=12)
    return jwt.encode({"sub": str(u["id"]), "role": u["role"], "exp": exp}, SECRET, algorithm="HS256")


def public(u):
    return {k: u[k] for k in ("id", "name", "email", "phone", "address", "role")}


@bp.post("/register")
def register():
    d = request.get_json(silent=True) or {}
    name, email, pw = (d.get("name") or "").strip(), (d.get("email") or "").strip().lower(), d.get("password") or ""
    if not name or not EMAIL_RE.match(email) or len(pw) < 6:
        return jsonify(error="name, valid email and password (min 6 chars) required"), 400
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
        return jsonify(error="email already registered"), 409
    cur = db.execute("INSERT INTO users(name,email,password_hash,phone,address) VALUES (?,?,?,?,?)",
                     (name, email, generate_password_hash(pw), d.get("phone"), d.get("address")))
    db.commit()
    u = db.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
    return jsonify(user=public(u), token=token_for(u)), 201


@bp.post("/login")
def login():
    d = request.get_json(silent=True) or {}
    u = get_db().execute("SELECT * FROM users WHERE email=?", ((d.get("email") or "").lower(),)).fetchone()
    if not u or not check_password_hash(u["password_hash"], d.get("password") or ""):
        return jsonify(error="invalid credentials"), 401
    return jsonify(user=public(u), token=token_for(u))


@bp.get("/me")
@require()
def me():
    u = get_db().execute("SELECT * FROM users WHERE id=?", (g.uid,)).fetchone()
    return (jsonify(public(u)), 200) if u else (jsonify(error="not found"), 404)


@bp.put("/me")
@require()
def update_me():
    d, db = request.get_json(silent=True) or {}, get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (g.uid,)).fetchone()
    db.execute("UPDATE users SET name=?, phone=?, address=? WHERE id=?",
               (d.get("name", u["name"]), d.get("phone", u["phone"]), d.get("address", u["address"]), g.uid))
    db.commit()
    return jsonify(public(db.execute("SELECT * FROM users WHERE id=?", (g.uid,)).fetchone()))


@bp.get("/internal/agents")  # internal only: the gateway refuses any path containing "internal"
def agents():
    rows = get_db().execute("SELECT id,name,phone FROM users WHERE role='delivery'").fetchall()
    return jsonify([dict(r) for r in rows])


def seed(db):
    if db.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        return
    for name, email, pw, role in [("Admin", "admin@food.local", "admin123", "admin"),
                                  ("Ravi Agent", "agent1@food.local", "agent123", "delivery"),
                                  ("Priya Agent", "agent2@food.local", "agent123", "delivery")]:
        db.execute("INSERT INTO users(name,email,password_hash,role,phone) VALUES (?,?,?,?,?)",
                   (name, email, generate_password_hash(pw), role, "9000000000"))


app = create_service("user-service", SCHEMA, bp, seed)

if __name__ == "__main__":
    run(app)
