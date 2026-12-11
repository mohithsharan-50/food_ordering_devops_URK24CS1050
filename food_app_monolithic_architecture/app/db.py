import sqlite3
from flask import g, current_app
from werkzeug.security import generate_password_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    phone TEXT,
    address TEXT,
    role TEXT NOT NULL DEFAULT 'customer',      -- customer | admin | delivery
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS restaurants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    cuisine TEXT,
    address TEXT,
    rating REAL DEFAULT 0,
    is_open INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS menu_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    restaurant_id INTEGER NOT NULL REFERENCES restaurants(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT,
    price REAL NOT NULL CHECK (price >= 0),
    available INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS cart_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    menu_item_id INTEGER NOT NULL REFERENCES menu_items(id) ON DELETE CASCADE,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    UNIQUE (user_id, menu_item_id)
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    restaurant_id INTEGER NOT NULL REFERENCES restaurants(id),
    status TEXT NOT NULL,
    subtotal REAL NOT NULL,
    delivery_fee REAL NOT NULL,
    total REAL NOT NULL,
    delivery_address TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    menu_item_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    price REAL NOT NULL,
    quantity INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS order_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    amount REAL NOT NULL,
    method TEXT NOT NULL,                        -- card | upi | cod
    status TEXT NOT NULL,                        -- SUCCESS | FAILED | PENDING | REFUNDED
    transaction_id TEXT,
    card_last4 TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id),
    agent_id INTEGER NOT NULL REFERENCES users(id),
    status TEXT NOT NULL,                        -- ASSIGNED | PICKED_UP | DELIVERED
    assigned_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(SCHEMA)
    if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        seed(db)
    db.commit()


def seed(db):
    """Demo data so the app is usable straight away."""
    users = [
        ("Admin", "admin@food.local", "admin123", "admin"),
        ("Ravi Agent", "agent1@food.local", "agent123", "delivery"),
        ("Priya Agent", "agent2@food.local", "agent123", "delivery"),
    ]
    for name, email, pw, role in users:
        db.execute(
            "INSERT INTO users(name,email,password_hash,role,phone) VALUES (?,?,?,?,?)",
            (name, email, generate_password_hash(pw), role, "9000000000"),
        )
    db.execute("INSERT INTO restaurants(name,cuisine,address,rating) VALUES "
               "('Spice Garden','Indian','12 Race Course Rd',4.4),"
               "('Pizza Hub','Italian','45 Avinashi Rd',4.1)")
    db.executemany(
        "INSERT INTO menu_items(restaurant_id,name,description,price) VALUES (?,?,?,?)",
        [
            (1, "Paneer Butter Masala", "Creamy tomato gravy", 220),
            (1, "Veg Biryani", "Basmati rice with veggies", 180),
            (1, "Butter Naan", "Soft tandoori bread", 40),
            (2, "Margherita Pizza", "Classic cheese pizza", 250),
            (2, "Garlic Bread", "Toasted with butter", 120),
        ],
    )
