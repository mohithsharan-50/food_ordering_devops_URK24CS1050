"""Feature 1: User account (register, login, profile) + JWT auth helpers."""
import datetime
import functools
import re

import jwt
from flask import Blueprint, current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db

bp = Blueprint("auth", __name__, url_prefix="/api/auth")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def make_token(user):
    payload = {
        "sub": str(user["id"]),
        "role": user["role"],
        "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=12),
    }
    return jwt.encode(payload, current_app.config["SECRET_KEY"], algorithm="HS256")


def login_required(*roles):
    """Protect a route. Optionally restrict to roles, e.g. @login_required('admin')."""
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            header = request.headers.get("Authorization", "")
            if not header.startswith("Bearer "):
                return jsonify(error="missing bearer token"), 401
            try:
                data = jwt.decode(header[7:], current_app.config["SECRET_KEY"], algorithms=["HS256"])
            except jwt.PyJWTError:
                return jsonify(error="invalid or expired token"), 401
            user = get_db().execute("SELECT * FROM users WHERE id=?", (int(data["sub"]),)).fetchone()
            if user is None:
                return jsonify(error="user not found"), 401
            if roles and user["role"] not in roles:
                return jsonify(error="forbidden"), 403
            g.user = user
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def public_user(u):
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
    cur = db.execute(
        "INSERT INTO users(name,email,password_hash,phone,address) VALUES (?,?,?,?,?)",
        (name, email, generate_password_hash(pw), d.get("phone"), d.get("address")),
    )
    db.commit()
    user = db.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
    return jsonify(user=public_user(user), token=make_token(user)), 201


@bp.post("/login")
def login():
    d = request.get_json(silent=True) or {}
    user = get_db().execute("SELECT * FROM users WHERE email=?", ((d.get("email") or "").lower(),)).fetchone()
    if not user or not check_password_hash(user["password_hash"], d.get("password") or ""):
        return jsonify(error="invalid credentials"), 401
    return jsonify(user=public_user(user), token=make_token(user))


@bp.get("/me")
@login_required()
def me():
    return jsonify(public_user(g.user))


@bp.put("/me")
@login_required()
def update_me():
    d = request.get_json(silent=True) or {}
    db = get_db()
    db.execute(
        "UPDATE users SET name=?, phone=?, address=? WHERE id=?",
        (d.get("name", g.user["name"]), d.get("phone", g.user["phone"]),
         d.get("address", g.user["address"]), g.user["id"]),
    )
    db.commit()
    return jsonify(public_user(db.execute("SELECT * FROM users WHERE id=?", (g.user["id"],)).fetchone()))
