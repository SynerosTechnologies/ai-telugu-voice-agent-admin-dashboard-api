"""SQLite user & role store (isolated from the read-only `temple_voice` Postgres DB)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from app.auth.security import hash_password, verify_password

Role = Literal["super_admin", "temple_admin"]
VALID_ROLES: tuple[str, ...] = ("super_admin", "temple_admin")


@dataclass(frozen=True)
class DashboardUserRecord:
    id: int
    username: str
    display_name: str
    role: Role
    temple_slugs: tuple[str, ...]
    active: bool
    created_at: str
    updated_at: str


def _row_to_user(row: sqlite3.Row) -> DashboardUserRecord:
    slugs = tuple(json.loads(row["temple_slugs"] or "[]"))
    return DashboardUserRecord(
        id=int(row["id"]),
        username=str(row["username"]),
        display_name=str(row["display_name"]),
        role=row["role"],
        temple_slugs=slugs,
        active=bool(row["active"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


class AuthUserStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS dashboard_users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('super_admin', 'temple_admin')),
                    temple_slugs TEXT NOT NULL DEFAULT '[]',
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def count_users(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM dashboard_users").fetchone()
            return int(row["cnt"]) if row else 0

    def get_by_username(self, username: str) -> DashboardUserRecord | None:
        norm = username.strip().lower()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM dashboard_users WHERE username = ?", (norm,)
            ).fetchone()
            return _row_to_user(row) if row else None

    def get_by_id(self, user_id: int) -> DashboardUserRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM dashboard_users WHERE id = ?", (user_id,)
            ).fetchone()
            return _row_to_user(row) if row else None

    def authenticate(self, username: str, password: str) -> DashboardUserRecord | None:
        norm = username.strip().lower()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM dashboard_users WHERE username = ?", (norm,)
            ).fetchone()
            if row is None or not bool(row["active"]):
                return None
            if not verify_password(password, str(row["password_hash"])):
                return None
            return _row_to_user(row)

    def list_users(self) -> list[DashboardUserRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM dashboard_users ORDER BY role ASC, username ASC"
            ).fetchall()
            return [_row_to_user(r) for r in rows]

    def create_user(
        self,
        *,
        username: str,
        display_name: str,
        password: str,
        role: Role,
        temple_slugs: list[str] | None = None,
        active: bool = True,
    ) -> DashboardUserRecord:
        norm_user = username.strip().lower()
        if not norm_user or len(norm_user) < 3:
            raise ValueError("username must be at least 3 characters")
        if role not in VALID_ROLES:
            raise ValueError(f"role must be one of {VALID_ROLES}")
        cleaned_slugs = sorted({s.strip() for s in (temple_slugs or []) if s.strip()})
        if role == "temple_admin" and not cleaned_slugs:
            raise ValueError("temple_admin requires at least one temple_slug")
        if role == "super_admin":
            cleaned_slugs = []

        now = datetime.now(UTC).isoformat()
        pw_hash = hash_password(password)
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO dashboard_users
                    (username, display_name, password_hash, role, temple_slugs, active, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    norm_user,
                    display_name.strip() or norm_user,
                    pw_hash,
                    role,
                    json.dumps(cleaned_slugs),
                    1 if active else 0,
                    now,
                    now,
                ),
            )
            conn.commit()
            user_id = int(cur.lastrowid)
        user = self.get_by_id(user_id)
        assert user is not None
        return user

    def update_user(
        self,
        user_id: int,
        *,
        display_name: str | None = None,
        role: Role | None = None,
        temple_slugs: list[str] | None = None,
        active: bool | None = None,
        password: str | None = None,
    ) -> DashboardUserRecord | None:
        existing = self.get_by_id(user_id)
        if existing is None:
            return None

        new_role: Role = role if role is not None else existing.role
        if new_role not in VALID_ROLES:
            raise ValueError(f"role must be one of {VALID_ROLES}")

        new_slugs = (
            sorted({s.strip() for s in temple_slugs if s.strip()})
            if temple_slugs is not None
            else list(existing.temple_slugs)
        )
        if new_role == "super_admin":
            new_slugs = []
        elif not new_slugs:
            raise ValueError("temple_admin requires at least one temple_slug")

        new_display = (
            display_name.strip() if display_name is not None else existing.display_name
        )
        new_active = existing.active if active is None else bool(active)
        now = datetime.now(UTC).isoformat()

        with self._connect() as conn:
            if password is not None:
                pw_hash = hash_password(password)
                conn.execute(
                    """
                    UPDATE dashboard_users
                    SET display_name = ?, role = ?, temple_slugs = ?, active = ?, password_hash = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_display,
                        new_role,
                        json.dumps(new_slugs),
                        1 if new_active else 0,
                        pw_hash,
                        now,
                        user_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE dashboard_users
                    SET display_name = ?, role = ?, temple_slugs = ?, active = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_display,
                        new_role,
                        json.dumps(new_slugs),
                        1 if new_active else 0,
                        now,
                        user_id,
                    ),
                )
            conn.commit()
        return self.get_by_id(user_id)

    def ensure_user(
        self,
        *,
        username: str,
        display_name: str,
        password: str,
        role: Role,
        temple_slugs: list[str] | None = None,
    ) -> bool:
        """Create user only if username does not already exist. Returns True if created."""
        if self.get_by_username(username) is not None:
            return False
        self.create_user(
            username=username,
            display_name=display_name,
            password=password,
            role=role,
            temple_slugs=temple_slugs,
        )
        return True
