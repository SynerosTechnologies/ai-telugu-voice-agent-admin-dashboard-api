"""Automatic PostgreSQL schema inspection, missing-table creation, and RBAC seeding.

Designed to be completely idempotent:
- Inspects existing tables in the target schema (default: `temple`).
- Creates only missing tables (`checkfirst=True`) so existing tables and data
  from `ai-telugu-voice-agent` (`temples`, `poojas`, `bookings`, `call_logs`,
  `call_consents`, `reviewers`, `improvement_candidates`, `improvement_events`)
  are never modified or dropped.
- Seeds default departments (`super_admin`, `temple_admin`), permissions, and
  department-permission mappings using `ON CONFLICT DO NOTHING`.
- Optionally syncs users from the local SQLite auth store (`./data/auth.db`)
  into `temple.dashboard_users` + `temple.user_temple_access`.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.schema import CreateIndex, CreateTable

from app.config import Settings
from app.db.models import SCHEMA, Base

log = logging.getLogger("dashboard.db.init")

_VALID_IDENT = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

# Default department & permission catalog. Users belong to a department and
# inherit only the permissions assigned to that department.
DEFAULT_DEPARTMENTS: tuple[dict[str, object], ...] = (
    {
        "name": "super_admin",
        "display_name": "Super Admin",
        "description": "Full access across all temples, departments, users, and knowledgebase.",
        "all_temples": True,
        "is_system": True,
    },
    {
        "name": "temple_admin",
        "display_name": "Temple Admin",
        "description": "Temple-scoped access to assigned temples, calls, bookings, and knowledgebase.",
        "all_temples": False,
        "is_system": True,
    },
)

DEFAULT_PERMISSIONS: tuple[dict[str, str], ...] = (
    {
        "code": "overview:read",
        "resource": "overview",
        "action": "read",
        "description": "View dashboard overview KPIs and daily trends",
    },
    {
        "code": "calls:read",
        "resource": "calls",
        "action": "read",
        "description": "View call logs and call metadata",
    },
    {
        "code": "transcripts:read",
        "resource": "transcripts",
        "action": "read",
        "description": "Read full call transcripts",
    },
    {
        "code": "temples:read",
        "resource": "temples",
        "action": "read",
        "description": "View temples and poojas catalogue",
    },
    {
        "code": "temples:write",
        "resource": "temples",
        "action": "write",
        "description": "Create and update temples",
    },
    {
        "code": "poojas:write",
        "resource": "poojas",
        "action": "write",
        "description": "Create and update poojas/sevas for a temple",
    },
    {
        "code": "knowledgebase:read",
        "resource": "knowledgebase",
        "action": "read",
        "description": "View temple and general knowledgebase documents",
    },
    {
        "code": "knowledgebase:write",
        "resource": "knowledgebase",
        "action": "write",
        "description": "Add and edit temple knowledgebase documents and entries",
    },
    {
        "code": "bookings:read",
        "resource": "bookings",
        "action": "read",
        "description": "View pooja bookings",
    },
    {
        "code": "improvement:read",
        "resource": "improvement",
        "action": "read",
        "description": "View improvement candidates, events, and reviewers",
    },
    {
        "code": "pii:unmask",
        "resource": "pii",
        "action": "unmask",
        "description": "View unmasked caller phone numbers and postal addresses",
    },
    {
        "code": "users:manage",
        "resource": "users",
        "action": "manage",
        "description": "Create, update, and deactivate dashboard users",
    },
    {
        "code": "departments:manage",
        "resource": "departments",
        "action": "manage",
        "description": "Create departments and assign permissions to departments",
    },
)

DEFAULT_DEPARTMENT_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "super_admin": tuple(p["code"] for p in DEFAULT_PERMISSIONS),
    "temple_admin": (
        "overview:read",
        "calls:read",
        "transcripts:read",
        "temples:read",
        "bookings:read",
        "knowledgebase:read",
    ),
}


@dataclass(frozen=True)
class SchemaInitReport:
    schema: str
    existing_tables: tuple[str, ...]
    missing_tables: tuple[str, ...]
    created_tables: tuple[str, ...]
    seeded_departments: int
    seeded_permissions: int
    seeded_department_permissions: int
    migrated_users: int


def _validate_schema_name(schema: str) -> str:
    if not _VALID_IDENT.match(schema):
        raise ValueError(f"Invalid PostgreSQL schema identifier: {schema!r}")
    return schema


def expected_table_names() -> list[str]:
    """Return all ORM table names in topological creation order."""
    return [table.name for table in Base.metadata.sorted_tables]


def inspect_schema_tables(conn: Connection, schema: str = SCHEMA) -> tuple[list[str], list[str]]:
    """Return (existing_tables, missing_tables) for `schema` without modifying the DB."""
    schema = _validate_schema_name(schema)
    inspector = inspect(conn)
    existing_set = set(inspector.get_table_names(schema=schema))
    expected = expected_table_names()
    existing = [t for t in expected if t in existing_set]
    missing = [t for t in expected if t not in existing_set]
    return existing, missing


def generate_create_ddl() -> str:
    """Render PostgreSQL DDL statements for all tables in `Base.metadata`."""
    dialect = postgresql.dialect()
    parts: list[str] = [f"CREATE SCHEMA IF NOT EXISTS {SCHEMA};"]
    for table in Base.metadata.sorted_tables:
        ddl = str(CreateTable(table, if_not_exists=True).compile(dialect=dialect)).strip()
        parts.append(f"{ddl};")
        for idx in sorted(table.indexes, key=lambda i: i.name or ""):
            idx_ddl = str(
                CreateIndex(idx, if_not_exists=True).compile(dialect=dialect)
            ).strip()
            parts.append(f"{idx_ddl};")
    return "\n\n".join(parts) + "\n"


def _ensure_ddl_privilege(conn: Connection, schema: str) -> None:
    schema_exists = conn.execute(
        text(
            "SELECT 1 FROM information_schema.schemata WHERE schema_name = :schema"
        ),
        {"schema": schema},
    ).scalar()

    if schema_exists:
        can_create = conn.execute(
            text("SELECT has_schema_privilege(current_user, :schema, 'CREATE')"),
            {"schema": schema},
        ).scalar()
    else:
        can_create = conn.execute(
            text(
                "SELECT has_database_privilege(current_user, current_database(), 'CREATE')"
            )
        ).scalar()

    if not can_create:
        current_user = conn.execute(text("SELECT current_user")).scalar()
        raise PermissionError(
            f"Database role '{current_user}' lacks CREATE privilege on schema '{schema}'. "
            "Configure PG_MIGRATOR_USER / PG_MIGRATOR_PASSWORD (e.g. temple_migrator) "
            "or run scripts/sql/001_ensure_tables.sql as a DDL-capable role."
        )


def seed_rbac_defaults(conn: Connection, schema: str = SCHEMA) -> tuple[int, int, int]:
    """Idempotently seed default departments, permissions, and mappings."""
    schema = _validate_schema_name(schema)

    depts_inserted = 0
    for dept in DEFAULT_DEPARTMENTS:
        res = conn.execute(
            text(
                f"""
                INSERT INTO {schema}.departments
                    (name, display_name, description, all_temples, is_system)
                VALUES (:name, :display_name, :description, :all_temples, :is_system)
                ON CONFLICT (name) DO NOTHING
                """
            ),
            dept,
        )
        depts_inserted += res.rowcount or 0

    perms_inserted = 0
    for perm in DEFAULT_PERMISSIONS:
        res = conn.execute(
            text(
                f"""
                INSERT INTO {schema}.permissions (code, resource, action, description)
                VALUES (:code, :resource, :action, :description)
                ON CONFLICT (code) DO NOTHING
                """
            ),
            perm,
        )
        perms_inserted += res.rowcount or 0

    links_inserted = 0
    for dept_name, perm_codes in DEFAULT_DEPARTMENT_PERMISSIONS.items():
        for code in perm_codes:
            res = conn.execute(
                text(
                    f"""
                    INSERT INTO {schema}.department_permissions (department_id, permission_id)
                    SELECT d.id, p.id
                    FROM {schema}.departments d
                    JOIN {schema}.permissions p ON p.code = :code
                    WHERE d.name = :dept_name
                    ON CONFLICT (department_id, permission_id) DO NOTHING
                    """
                ),
                {"dept_name": dept_name, "code": code},
            )
            links_inserted += res.rowcount or 0

    return depts_inserted, perms_inserted, links_inserted


def migrate_sqlite_users(
    conn: Connection, sqlite_path: Path, schema: str = SCHEMA
) -> int:
    """Copy users from local SQLite auth.db into Postgres if they do not exist yet."""
    schema = _validate_schema_name(schema)
    if not sqlite_path.exists():
        return 0

    import json
    import sqlite3

    with sqlite3.connect(sqlite_path, timeout=10.0) as sconn:
        sconn.row_factory = sqlite3.Row
        has_table = sconn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dashboard_users'"
        ).fetchone()
        if not has_table:
            return 0
        rows = sconn.execute("SELECT * FROM dashboard_users").fetchall()

    migrated = 0
    for row in rows:
        dept_id = conn.execute(
            text(f"SELECT id FROM {schema}.departments WHERE name = :dept"),
            {"dept": str(row["role"])},
        ).scalar()
        if dept_id is None:
            continue

        inserted_id = conn.execute(
            text(
                f"""
                INSERT INTO {schema}.dashboard_users
                    (username, display_name, password_hash, department_id, active)
                VALUES (:username, :display_name, :password_hash, :department_id, :active)
                ON CONFLICT (username) DO NOTHING
                RETURNING id
                """
            ),
            {
                "username": str(row["username"]).strip().lower(),
                "display_name": str(row["display_name"]),
                "password_hash": str(row["password_hash"]),
                "department_id": int(dept_id),
                "active": bool(row["active"]),
            },
        ).scalar()

        if inserted_id is None:
            continue
        migrated += 1

        slugs = json.loads(row["temple_slugs"] or "[]")
        for slug in slugs:
            conn.execute(
                text(
                    f"""
                    INSERT INTO {schema}.user_temple_access (user_id, temple_id)
                    SELECT :user_id, t.id
                    FROM {schema}.temples t
                    WHERE t.slug = :slug
                    ON CONFLICT (user_id, temple_id) DO NOTHING
                    """
                ),
                {"user_id": int(inserted_id), "slug": str(slug)},
            )

    return migrated


def ensure_tables_sync(
    conn: Connection,
    *,
    schema: str = SCHEMA,
    dry_run: bool = False,
    seed_defaults: bool = True,
    sqlite_auth_path: Path | None = None,
) -> SchemaInitReport:
    """Inspect `schema`, create any missing tables, and optionally seed RBAC defaults."""
    schema = _validate_schema_name(schema)
    if schema != SCHEMA:
        raise ValueError(
            f"ORM metadata is bound to schema '{SCHEMA}', got '{schema}'"
        )

    existing, missing = inspect_schema_tables(conn, schema=schema)
    if dry_run:
        return SchemaInitReport(
            schema=schema,
            existing_tables=tuple(existing),
            missing_tables=tuple(missing),
            created_tables=(),
            seeded_departments=0,
            seeded_permissions=0,
            seeded_department_permissions=0,
            migrated_users=0,
        )

    created: list[str] = []
    if missing:
        _ensure_ddl_privilege(conn, schema)
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {schema}"))
        tables_to_create = [
            t for t in Base.metadata.sorted_tables if t.name in set(missing)
        ]
        Base.metadata.create_all(conn, tables=tables_to_create, checkfirst=True)
        created = [t.name for t in tables_to_create]
        log.info("created missing tables in schema=%s: %s", schema, created)

    depts_n = perms_n = links_n = 0
    if seed_defaults:
        depts_n, perms_n, links_n = seed_rbac_defaults(conn, schema=schema)

    migrated_n = 0
    if sqlite_auth_path is not None:
        migrated_n = migrate_sqlite_users(conn, sqlite_auth_path, schema=schema)

    return SchemaInitReport(
        schema=schema,
        existing_tables=tuple(existing),
        missing_tables=tuple(missing),
        created_tables=tuple(created),
        seeded_departments=depts_n,
        seeded_permissions=perms_n,
        seeded_department_permissions=links_n,
        migrated_users=migrated_n,
    )


async def ensure_database_schema(
    settings: Settings,
    *,
    dry_run: bool = False,
    seed_defaults: bool = True,
    migrate_sqlite: bool = False,
) -> SchemaInitReport:
    """Async entrypoint for startup hook or CLI."""
    engine = create_async_engine(
        settings.migrator_database_url,
        pool_pre_ping=True,
    )
    try:
        async with engine.begin() as async_conn:
            sqlite_path = (
                settings.resolved_auth_db_path if migrate_sqlite else None
            )
            return await async_conn.run_sync(
                lambda sync_conn: ensure_tables_sync(
                    sync_conn,
                    schema=settings.pg_schema,
                    dry_run=dry_run,
                    seed_defaults=seed_defaults,
                    sqlite_auth_path=sqlite_path,
                )
            )
    finally:
        await engine.dispose()


def ensure_database_schema_sync(
    settings: Settings,
    *,
    dry_run: bool = False,
    seed_defaults: bool = True,
    migrate_sqlite: bool = False,
) -> SchemaInitReport:
    """Synchronous entrypoint for CLI scripts."""
    engine = create_engine(settings.migrator_database_url, pool_pre_ping=True)
    try:
        with engine.begin() as conn:
            sqlite_path = (
                settings.resolved_auth_db_path if migrate_sqlite else None
            )
            return ensure_tables_sync(
                conn,
                schema=settings.pg_schema,
                dry_run=dry_run,
                seed_defaults=seed_defaults,
                sqlite_auth_path=sqlite_path,
            )
    finally:
        engine.dispose()
