"""CLI to inspect the PostgreSQL `temple` schema and create any missing tables.

Examples:
    # Read-only check (no DB modifications):
    python -m scripts.init_db --check

    # Print the full CREATE TABLE IF NOT EXISTS DDL without connecting to Postgres:
    python -m scripts.init_db --print-sql

    # Create missing tables and seed default roles & permissions:
    python -m scripts.init_db

    # Create missing tables, seed defaults, and migrate users from ./data/auth.db:
    python -m scripts.init_db --migrate-sqlite-users
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow running both as `python -m scripts.init_db` and `python scripts/init_db.py`.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.config import get_settings
from app.db.init_db import ensure_database_schema_sync, generate_create_ddl


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect and auto-create missing tables in the PostgreSQL `temple` schema."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Read-only inspection: report existing and missing tables without creating anything.",
    )
    parser.add_argument(
        "--print-sql",
        action="store_true",
        help="Print idempotent PostgreSQL DDL for all tables and exit.",
    )
    parser.add_argument(
        "--no-seed",
        action="store_true",
        help="Skip seeding default roles and permissions.",
    )
    parser.add_argument(
        "--migrate-sqlite-users",
        action="store_true",
        help="Copy existing users from AUTH_DB_PATH (SQLite) into PostgreSQL if missing.",
    )
    args = parser.parse_args(argv)

    if args.print_sql:
        print(generate_create_ddl(), end="")
        return 0

    settings = get_settings()
    try:
        report = ensure_database_schema_sync(
            settings,
            dry_run=args.check,
            seed_defaults=not args.no_seed,
            migrate_sqlite=args.migrate_sqlite_users,
        )
    except PermissionError as exc:
        print(f"PERMISSION ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(f"Schema: {report.schema}")
    print(f"Existing tables ({len(report.existing_tables)}): {', '.join(report.existing_tables) or 'none'}")
    print(f"Missing tables  ({len(report.missing_tables)}): {', '.join(report.missing_tables) or 'none'}")
    if not args.check:
        print(f"Created tables  ({len(report.created_tables)}): {', '.join(report.created_tables) or 'none'}")
        print(
            "Seeded defaults: "
            f"departments={report.seeded_departments}, "
            f"permissions={report.seeded_permissions}, "
            f"department_permissions={report.seeded_department_permissions}"
        )
        if args.migrate_sqlite_users:
            print(f"Migrated SQLite users: {report.migrated_users}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
