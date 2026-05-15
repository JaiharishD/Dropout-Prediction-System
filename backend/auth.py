from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Dict, Optional

from werkzeug.security import check_password_hash, generate_password_hash

try:
    from .supabase_sync import SupabaseSync
except ImportError:
    from supabase_sync import SupabaseSync


class AuthStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.supabase = SupabaseSync()
        self.supabase_init_error: Optional[str] = None
        if self.supabase.enabled:
            try:
                self._init_supabase()
                return
            except Exception as exc:
                self.supabase_init_error = str(exc)
                self.supabase.enabled = False
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    full_name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL
                )
                """
            )
            count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
            if count == 0:
                conn.executemany(
                    "INSERT INTO users(full_name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                    [
                        ("System Admin", "admin@dropout.local", generate_password_hash("Admin@123"), "admin"),
                    ],
                )
            admin_exists = conn.execute("SELECT id FROM users WHERE lower(email) = 'admin@dropout.local'").fetchone()
            if admin_exists is None:
                conn.execute(
                    "INSERT INTO users(full_name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                    ("System Admin", "admin@dropout.local", generate_password_hash("Admin@123"), "admin"),
                )
            conn.execute("DELETE FROM users WHERE lower(email) = 'mentor@dropout.local' AND role = 'mentor'")
            conn.commit()

    def _init_supabase(self) -> None:
        admin = self.supabase.select("app_users", {"email": "admin@dropout.local"})
        if not admin:
            self.supabase.insert(
                "app_users",
                {
                    "full_name": "System Admin",
                    "email": "admin@dropout.local",
                    "password_hash": generate_password_hash("Admin@123"),
                    "role": "admin",
                },
            )
        demo_mentors = self.supabase.select("app_users", {"email": "mentor@dropout.local"})
        for user in demo_mentors:
            if user.get("role") == "mentor":
                self.supabase.delete("app_users", {"id": user["id"]})

    def authenticate(self, email: str, password: str) -> Optional[Dict]:
        if self.supabase.enabled:
            users = self.supabase.select("app_users", {"email": email.strip().lower()})
            if not users:
                return None
            user = users[0]
            if not check_password_hash(user["password_hash"], password):
                return None
            return {
                "id": user["id"],
                "full_name": user["full_name"],
                "email": user["email"],
                "role": user["role"],
            }
        with self._connect() as conn:
            user = conn.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
            if user is None:
                return None
            if not check_password_hash(user["password_hash"], password):
                return None
            return {
                "id": user["id"],
                "full_name": user["full_name"],
                "email": user["email"],
                "role": user["role"],
            }

    def get_user(self, user_id: int) -> Optional[Dict]:
        if self.supabase.enabled:
            try:
                users = self.supabase.select("app_users", {"id": user_id})
            except Exception:
                # Invalid/legacy session IDs (e.g. old integer ID vs UUID) should not crash requests.
                return None
            if not users:
                return None
            user = users[0]
            return {
                "id": user["id"],
                "full_name": user["full_name"],
                "email": user["email"],
                "role": user["role"],
            }
        with self._connect() as conn:
            user = conn.execute("SELECT id, full_name, email, role FROM users WHERE id = ?", (user_id,)).fetchone()
            if user is None:
                return None
            return dict(user)

    def list_users(self) -> list[Dict]:
        if self.supabase.enabled:
            users = self.supabase.select("app_users", order="role.asc,full_name.asc")
            return [
                {"id": user["id"], "full_name": user["full_name"], "email": user["email"], "role": user["role"]}
                for user in users
            ]
        with self._connect() as conn:
            rows = conn.execute("SELECT id, full_name, email, role FROM users ORDER BY role, full_name").fetchall()
            return [dict(row) for row in rows]

    def delete_user(self, user_id: int) -> None:
        if self.supabase.enabled:
            users = self.supabase.select("app_users", {"id": user_id})
            if not users:
                raise ValueError("User not found.")
            if users[0]["role"] != "mentor":
                raise ValueError("Only mentor users can be removed from this panel.")
            self.supabase.delete("app_users", {"id": user_id})
            return
        with self._connect() as conn:
            row = conn.execute("SELECT id, role FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise ValueError("User not found.")
            if row["role"] != "mentor":
                raise ValueError("Only mentor users can be removed from this panel.")
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()

    def create_user(self, full_name: str, email: str, password: str, role: str) -> Dict:
        if role not in {"admin", "mentor"}:
            raise ValueError("Invalid role.")
        if self.supabase.enabled:
            row = self.supabase.insert(
                "app_users",
                {
                    "full_name": full_name.strip(),
                    "email": email.strip().lower(),
                    "password_hash": generate_password_hash(password),
                    "role": role,
                },
            )
            return {"id": row["id"], "full_name": row["full_name"], "email": row["email"], "role": row["role"]}
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO users(full_name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                (full_name.strip(), email.strip().lower(), generate_password_hash(password), role),
            )
            conn.commit()
            row = conn.execute("SELECT id, full_name, email, role FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
            return dict(row)
