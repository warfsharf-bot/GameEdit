"""SQLite persistence layer for users, orders, idempotent payments, and polling offset."""

from __future__ import annotations

import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class BotDatabase:
    """Thread-safe SQLite store (WAL mode) for GameEdit PRO Telegram Bot."""

    def __init__(self, db_path: Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    telegram_id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL DEFAULT '',
                    first_name TEXT NOT NULL DEFAULT '',
                    email TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'idle',
                    selected_plan TEXT NOT NULL DEFAULT '',
                    pending_email TEXT NOT NULL DEFAULT '',
                    pending_order_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS orders (
                    order_id TEXT PRIMARY KEY,
                    telegram_id INTEGER NOT NULL,
                    username TEXT NOT NULL DEFAULT '',
                    plan_id TEXT NOT NULL,
                    plan_name TEXT NOT NULL,
                    days INTEGER,
                    amount_kopeks INTEGER NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'RUB',
                    payment_method TEXT NOT NULL DEFAULT 'stars',
                    email TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    license_key TEXT NOT NULL DEFAULT '',
                    telegram_payment_charge_id TEXT NOT NULL DEFAULT '',
                    provider_payment_charge_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    paid_at TEXT NOT NULL DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_orders_tg ON orders(telegram_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_orders_email ON orders(email);
                CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
                CREATE INDEX IF NOT EXISTS idx_orders_provider_charge ON orders(payment_method, provider_payment_charge_id);

                CREATE TABLE IF NOT EXISTS kv_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            self._conn.commit()
            user_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(users)").fetchall()}
            if "pending_order_id" not in user_cols:
                self._conn.execute("ALTER TABLE users ADD COLUMN pending_order_id TEXT NOT NULL DEFAULT ''")
            order_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(orders)").fetchall()}
            if "payment_method" not in order_cols:
                self._conn.execute("ALTER TABLE orders ADD COLUMN payment_method TEXT NOT NULL DEFAULT 'yookassa'")
            self._conn.commit()

    # --- Update Offset ---

    def get_last_update_id(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM kv_state WHERE key = 'last_update_id'"
            ).fetchone()
            return int(row["value"]) if row else 0

    def set_last_update_id(self, update_id: int) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO kv_state(key, value) VALUES ('last_update_id', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (str(int(update_id)),),
            )
            self._conn.commit()

    # --- Users ---

    def upsert_user(
        self,
        telegram_id: int,
        *,
        username: str = "",
        first_name: str = "",
    ) -> dict[str, Any]:
        now = _utc_now()
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM users WHERE telegram_id = ?",
                (telegram_id,),
            ).fetchone()
            if existing is None:
                self._conn.execute(
                    """
                    INSERT INTO users(telegram_id, username, first_name, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (telegram_id, username or "", first_name or "", now, now),
                )
            else:
                self._conn.execute(
                    """
                    UPDATE users
                    SET username = ?, first_name = ?, updated_at = ?
                    WHERE telegram_id = ?
                    """,
                    (username or existing["username"], first_name or existing["first_name"], now, telegram_id),
                )
            self._conn.commit()
            return dict(
                self._conn.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
            )

    def get_user(self, telegram_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM users WHERE telegram_id = ?",
                (telegram_id,),
            ).fetchone()
            return dict(row) if row else None

    def find_user_by_email(self, email: str) -> dict[str, Any] | None:
        clean = str(email or "").strip().lower()
        if not clean:
            return None
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM users
                WHERE lower(email) = ? OR lower(pending_email) = ?
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (clean, clean),
            ).fetchone()
            return dict(row) if row else None

    def update_user_state(
        self,
        telegram_id: int,
        *,
        state: str | None = None,
        selected_plan: str | None = None,
        email: str | None = None,
        pending_email: str | None = None,
        pending_order_id: str | None = None,
    ) -> None:
        updates: list[str] = ["updated_at = ?"]
        params: list[Any] = [_utc_now()]
        if state is not None:
            updates.append("state = ?")
            params.append(state)
        if selected_plan is not None:
            updates.append("selected_plan = ?")
            params.append(selected_plan)
        if email is not None:
            updates.append("email = ?")
            params.append(email.strip().lower())
        if pending_email is not None:
            updates.append("pending_email = ?")
            params.append(pending_email.strip().lower())
        if pending_order_id is not None:
            updates.append("pending_order_id = ?")
            params.append(pending_order_id.strip())
        params.append(telegram_id)
        with self._lock:
            self._conn.execute(
                f"UPDATE users SET {', '.join(updates)} WHERE telegram_id = ?",
                tuple(params),
            )
            self._conn.commit()

    # --- Orders ---

    def create_order(
        self,
        *,
        telegram_id: int,
        username: str,
        plan_id: str,
        plan_name: str,
        days: int | None,
        amount_kopeks: int,
        email: str,
        currency: str = "RUB",
        payment_method: str = "stars",
        status: str = "pending",
        license_key: str = "",
        telegram_payment_charge_id: str = "",
        provider_payment_charge_id: str = "",
    ) -> dict[str, Any]:
        now = _utc_now()
        order_id = f"GE-{datetime.now(timezone.utc).strftime('%y%m%d%H%M%S')}-{secrets.token_hex(3).upper()}"
        paid_at = now if status in {"paid", "paid_awaiting_email"} else ""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO orders(
                    order_id, telegram_id, username, plan_id, plan_name, days,
                    amount_kopeks, currency, payment_method, email, status, license_key,
                    telegram_payment_charge_id, provider_payment_charge_id, created_at, paid_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_id,
                    telegram_id,
                    username or "",
                    plan_id,
                    plan_name,
                    days,
                    int(amount_kopeks),
                    currency,
                    payment_method,
                    email.strip().lower(),
                    status,
                    license_key,
                    telegram_payment_charge_id,
                    provider_payment_charge_id,
                    now,
                    paid_at,
                ),
            )
            self._conn.commit()
            return dict(
                self._conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
            )

    def get_order_by_provider_charge(
        self,
        payment_method: str,
        provider_payment_charge_id: str,
    ) -> dict[str, Any] | None:
        charge = str(provider_payment_charge_id or "").strip()
        if not charge:
            return None
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM orders
                WHERE payment_method = ? AND provider_payment_charge_id = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (payment_method, charge),
            ).fetchone()
            return dict(row) if row else None

    def get_latest_awaiting_email_order(self, telegram_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM orders
                WHERE telegram_id = ? AND status = 'paid_awaiting_email'
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (telegram_id,),
            ).fetchone()
            return dict(row) if row else None

    def bind_email_and_mark_paid(
        self,
        order_id: str,
        *,
        email: str,
        license_key: str,
    ) -> tuple[dict[str, Any], bool]:
        clean_email = email.strip().lower()
        with self._lock:
            row = self._conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
            if row is None:
                raise KeyError(f"Order not found: {order_id}")
            if row["status"] == "paid" and row["license_key"]:
                return dict(row), False
            now = _utc_now()
            self._conn.execute(
                """
                UPDATE orders
                SET email = ?, status = 'paid', license_key = ?, paid_at = COALESCE(NULLIF(paid_at, ''), ?)
                WHERE order_id = ?
                """,
                (clean_email, license_key, now, order_id),
            )
            self._conn.commit()
            updated = self._conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
            return dict(updated), True

    def list_paid_orders_by_email(
        self,
        email: str,
        *,
        telegram_id: int | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        clean = str(email or "").strip().lower()
        if not clean:
            return []
        with self._lock:
            if telegram_id is not None:
                rows = self._conn.execute(
                    """
                    SELECT * FROM orders
                    WHERE lower(email) = ? AND telegram_id = ? AND status = 'paid' AND license_key != ''
                    ORDER BY paid_at DESC, created_at DESC
                    LIMIT ?
                    """,
                    (clean, int(telegram_id), limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT * FROM orders
                    WHERE lower(email) = ? AND status = 'paid' AND license_key != ''
                    ORDER BY paid_at DESC, created_at DESC
                    LIMIT ?
                    """,
                    (clean, limit),
                ).fetchall()
            return [dict(r) for r in rows]

    def attach_orders_by_email(
        self,
        email: str,
        telegram_id: int,
        username: str = "",
        *,
        proof_id: str = "",
    ) -> int:
        """Bind web-purchased orders (telegram_id=0) matching email + proof (contractId/order_id) to Telegram user."""
        clean = str(email or "").strip().lower()
        proof = str(proof_id or "").strip()
        if not clean or not telegram_id or not proof:
            return 0
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE orders
                SET telegram_id = ?, username = CASE WHEN username = '' THEN ? ELSE username END
                WHERE lower(email) = ?
                  AND telegram_id = 0
                  AND status = 'paid'
                  AND (
                      lower(provider_payment_charge_id) = lower(?)
                      OR lower(order_id) = lower(?)
                  )
                """,
                (int(telegram_id), username or "", clean, proof, proof),
            )
            self._conn.commit()
            return int(cur.rowcount or 0)

    def update_order_status(self, order_id: str, status: str) -> dict[str, Any] | None:
        with self._lock:
            self._conn.execute(
                "UPDATE orders SET status = ? WHERE order_id = ? AND status != 'paid'",
                (status, order_id),
            )
            self._conn.commit()
            return self.get_order(order_id)

    def get_order(self, order_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM orders WHERE order_id = ?",
                (order_id,),
            ).fetchone()
            return dict(row) if row else None

    def mark_order_paid(
        self,
        order_id: str,
        *,
        license_key: str,
        telegram_payment_charge_id: str,
        provider_payment_charge_id: str,
    ) -> tuple[dict[str, Any], bool]:
        """Idempotently mark an order as paid and store its minted license key.

        Returns `(order_dict, newly_paid)`. If the order was already marked paid,
        returns the previously minted key without overwriting it.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM orders WHERE order_id = ?",
                (order_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Order not found: {order_id}")
            if row["status"] == "paid" and row["license_key"]:
                return dict(row), False

            now = _utc_now()
            self._conn.execute(
                """
                UPDATE orders
                SET status = 'paid',
                    license_key = ?,
                    telegram_payment_charge_id = ?,
                    provider_payment_charge_id = ?,
                    paid_at = ?
                WHERE order_id = ?
                """,
                (
                    license_key,
                    telegram_payment_charge_id,
                    provider_payment_charge_id,
                    now,
                    order_id,
                ),
            )
            self._conn.commit()
            updated = self._conn.execute(
                "SELECT * FROM orders WHERE order_id = ?",
                (order_id,),
            ).fetchone()
            return dict(updated), True

    def list_user_paid_orders(self, telegram_id: int, *, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM orders
                WHERE telegram_id = ? AND status = 'paid'
                ORDER BY paid_at DESC, created_at DESC
                LIMIT ?
                """,
                (telegram_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_recent_paid_orders(self, *, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM orders
                WHERE status = 'paid'
                ORDER BY paid_at DESC, created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def find_orders(self, query: str, *, limit: int = 15) -> list[dict[str, Any]]:
        q = query.strip().lower()
        with self._lock:
            if q.isdigit():
                rows = self._conn.execute(
                    """
                    SELECT * FROM orders
                    WHERE telegram_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (int(q), limit),
                ).fetchall()
            else:
                like = f"%{q}%"
                rows = self._conn.execute(
                    """
                    SELECT * FROM orders
                    WHERE lower(email) LIKE ? OR lower(order_id) LIKE ? OR lower(username) LIKE ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (like, like, like, limit),
                ).fetchall()
            return [dict(r) for r in rows]

    def get_stats(self) -> dict[str, Any]:
        with self._lock:
            users_count = int(self._conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
            paid_row = self._conn.execute(
                """
                SELECT
                    COUNT(*) AS cnt,
                    COALESCE(SUM(CASE WHEN currency = 'RUB' THEN amount_kopeks ELSE 0 END), 0) AS total_kopeks,
                    COALESCE(SUM(CASE WHEN currency = 'XTR' THEN amount_kopeks ELSE 0 END), 0) AS total_stars
                FROM orders
                WHERE status = 'paid'
                """
            ).fetchone()
            pending_sbp = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM orders WHERE status = 'awaiting_approval'"
                ).fetchone()[0]
            )
            by_plan_rows = self._conn.execute(
                """
                SELECT
                    plan_id,
                    COUNT(*) AS cnt,
                    COALESCE(SUM(CASE WHEN currency = 'RUB' THEN amount_kopeks ELSE 0 END), 0) AS total_kopeks,
                    COALESCE(SUM(CASE WHEN currency = 'XTR' THEN amount_kopeks ELSE 0 END), 0) AS total_stars
                FROM orders
                WHERE status = 'paid'
                GROUP BY plan_id
                """
            ).fetchall()
            return {
                "users_count": users_count,
                "paid_orders": int(paid_row["cnt"]),
                "pending_approvals": pending_sbp,
                "revenue_rub": int(paid_row["total_kopeks"]) // 100,
                "revenue_stars": int(paid_row["total_stars"]),
                "by_plan": {
                    row["plan_id"]: {
                        "count": int(row["cnt"]),
                        "revenue_rub": int(row["total_kopeks"]) // 100,
                        "revenue_stars": int(row["total_stars"]),
                    }
                    for row in by_plan_rows
                },
            }
