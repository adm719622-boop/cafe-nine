"""طبقة قاعدة البيانات — SQLite بملف واحد، بلا خدمة خارجية.

مصممة لتعمل بلا صيانة: كل الدوال متزامنة وقصيرة، والحماية بقفل واحد.
"""

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone

DB_PATH = os.getenv("DB_PATH", "data/cafe.db")

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS products(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS carts(
    user_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    qty INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY(user_id, product_id)
);
CREATE TABLE IF NOT EXISTS orders(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    items TEXT NOT NULL,
    total INTEGER NOT NULL,
    address TEXT NOT NULL,
    phone TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

SEED_PRODUCTS = [
    ("قهوة ساخنة", "قهوة سودانية", "قهوة بالحبهان والزنجبيل", 1500),
    ("قهوة ساخنة", "إسبريسو", "شوت مركز", 2000),
    ("قهوة ساخنة", "كابتشينو", "إسبريسو مع رغوة حليب", 3000),
    ("قهوة ساخنة", "لاتيه", "حليب مخملي وقهوة", 3500),
    ("مشروبات باردة", "آيس لاتيه", "لاتيه بارد مع ثلج", 3500),
    ("مشروبات باردة", "عصير مانجو", "مانجو طبيعي", 3000),
    ("مشروبات باردة", "ليموناضة", "ليمون ونعناع", 2500),
    ("شاي وأعشاب", "شاي كرك", "شاي بالحليب والهيل", 1500),
    ("شاي وأعشاب", "كركديه", "بارد أو ساخن", 1500),
    ("حلويات", "كرواسون", "طازج من الفرن", 2000),
    ("حلويات", "كيكة تمر", "قطعة مع صوص الكراميل", 2500),
    ("عروض", "عرض الإفطار", "كابتشينو + كرواسون بسعر مميز", 4000),
    ("عروض", "عرض الشلة", "قهوتان سودانيتان + كيكة", 4500),
]

DEFAULT_SETTINGS = {
    "delivery_fee": "1500",
    "min_order": "3000",
    "delivery_text": "التوصيل داخل المدينة من 9 صباحًا إلى 11 مساءً. رسوم التوصيل 1500 جنيه.",
}


def init() -> None:
    global _conn
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    _conn.row_factory = sqlite3.Row
    with _lock:
        _conn.executescript(SCHEMA)
        _conn.commit()
        if _conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
            _conn.executemany(
                "INSERT INTO products(category, name, description, price) VALUES (?,?,?,?)",
                SEED_PRODUCTS,
            )
        for key, value in DEFAULT_SETTINGS.items():
            _conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES (?,?)", (key, value)
            )
        _conn.commit()


def _exec(sql: str, params: tuple = ()):
    with _lock:
        cur = _conn.execute(sql, params)
        _conn.commit()
        return cur


def _all(sql: str, params: tuple = ()):
    with _lock:
        return _conn.execute(sql, params).fetchall()


def _one(sql: str, params: tuple = ()):
    with _lock:
        return _conn.execute(sql, params).fetchone()


# ------------------------------------------------------------------ settings
def get_setting(key: str, default: str = "") -> str:
    row = _one("SELECT value FROM settings WHERE key=?", (key,))
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    _exec("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (key, value))


# ------------------------------------------------------------------ products
CATEGORIES = ["قهوة ساخنة", "مشروبات باردة", "شاي وأعشاب", "حلويات", "عروض"]


def categories() -> list[str]:
    rows = _all("SELECT DISTINCT category FROM products WHERE active=1")
    found = {r["category"] for r in rows}
    return [c for c in CATEGORIES if c in found]


def products_in(category: str) -> list[sqlite3.Row]:
    return _all(
        "SELECT * FROM products WHERE category=? AND active=1 ORDER BY id", (category,)
    )


def product(pid: int):
    return _one("SELECT * FROM products WHERE id=?", (pid,))


def all_products() -> list[sqlite3.Row]:
    return _all("SELECT * FROM products ORDER BY category, id")


def add_product(category: str, name: str, description: str, price: int) -> int:
    cur = _exec(
        "INSERT INTO products(category, name, description, price) VALUES (?,?,?,?)",
        (category, name, description, price),
    )
    return cur.lastrowid


def set_price(pid: int, price: int) -> None:
    _exec("UPDATE products SET price=? WHERE id=?", (price, pid))


def set_active(pid: int, active: bool) -> None:
    _exec("UPDATE products SET active=? WHERE id=?", (1 if active else 0, pid))


# ------------------------------------------------------------------ cart
def cart_add(user_id: int, pid: int, qty: int = 1) -> None:
    _exec(
        "INSERT INTO carts(user_id, product_id, qty) VALUES (?,?,?) "
        "ON CONFLICT(user_id, product_id) DO UPDATE SET qty = qty + excluded.qty",
        (user_id, pid, qty),
    )


def cart_set(user_id: int, pid: int, qty: int) -> None:
    if qty <= 0:
        cart_remove(user_id, pid)
    else:
        _exec(
            "INSERT OR REPLACE INTO carts(user_id, product_id, qty) VALUES (?,?,?)",
            (user_id, pid, qty),
        )


def cart_remove(user_id: int, pid: int) -> None:
    _exec("DELETE FROM carts WHERE user_id=? AND product_id=?", (user_id, pid))


def cart_clear(user_id: int) -> None:
    _exec("DELETE FROM carts WHERE user_id=?", (user_id,))


def cart_items(user_id: int) -> list[dict]:
    rows = _all(
        "SELECT c.product_id, c.qty, p.name, p.price FROM carts c "
        "JOIN products p ON p.id=c.product_id WHERE c.user_id=? ORDER BY p.category, p.name",
        (user_id,),
    )
    return [
        {"pid": r["product_id"], "qty": r["qty"], "name": r["name"],
         "price": r["price"], "sum": r["price"] * r["qty"]}
        for r in rows
    ]


def cart_total(user_id: int) -> int:
    return sum(i["sum"] for i in cart_items(user_id))


# ------------------------------------------------------------------ orders
STATUS_LABELS = {
    "new": "🆕 مستلم",
    "preparing": "👨‍🍳 قيد التحضير",
    "delivering": "🛵 في الطريق",
    "done": "✅ مكتمل",
    "canceled": "❌ ملغي",
}


def create_order(user_id: int, username: str, items: list[dict], total: int,
                 address: str, phone: str, note: str) -> int:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cur = _exec(
        "INSERT INTO orders(user_id, username, items, total, address, phone, note, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (user_id, username, json.dumps(items, ensure_ascii=False), total,
         address, phone, note, now),
    )
    return cur.lastrowid


def order(oid: int):
    return _one("SELECT * FROM orders WHERE id=?", (oid,))


def user_orders(user_id: int, limit: int = 10) -> list[sqlite3.Row]:
    return _all(
        "SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit)
    )


def pending_orders(limit: int = 15) -> list[sqlite3.Row]:
    return _all(
        "SELECT * FROM orders WHERE status IN ('new','preparing','delivering') "
        "ORDER BY id DESC LIMIT ?", (limit,)
    )


def all_orders(limit: int = 15) -> list[sqlite3.Row]:
    return _all("SELECT * FROM orders ORDER BY id DESC LIMIT ?", (limit,))


def set_status(oid: int, status: str) -> None:
    _exec("UPDATE orders SET status=? WHERE id=?", (status, oid))


def items_text(items_json: str) -> str:
    try:
        items = json.loads(items_json)
    except ValueError:
        return ""
    return "\n".join(f"• {i['name']} × {i['qty']} — {i['sum']:,}" for i in items)
