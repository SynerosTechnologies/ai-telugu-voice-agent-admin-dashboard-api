"""Unit tests for automatic schema inspection, DDL generation, and init scripts."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.auth.store import AuthUserStore
from app.config import Settings
from app.db import init_db
from app.db.models import Base
from scripts import init_db as init_db_cli


def test_expected_tables_include_core_and_new_tables():
    names = set(init_db.expected_table_names())
    # Existing core tables from ai-telugu-voice-agent
    assert {
        "temples",
        "poojas",
        "bookings",
        "call_logs",
        "call_consents",
        "reviewers",
        "improvement_candidates",
        "improvement_events",
    } <= names
    # New Department-RBAC & Knowledgebase tables
    assert {
        "departments",
        "permissions",
        "department_permissions",
        "dashboard_users",
        "user_temple_access",
        "knowledge_documents",
        "knowledge_entries",
    } <= names
    # Redundant tables removed
    assert "roles" not in names
    assert "role_permissions" not in names
    assert "user_permissions" not in names


def test_generate_create_ddl_is_idempotent():
    ddl = init_db.generate_create_ddl()
    assert "CREATE SCHEMA IF NOT EXISTS temple;" in ddl
    assert "DEFAULT true()" not in ddl
    assert "DEFAULT false()" not in ddl
    for table_name in init_db.expected_table_names():
        assert f"CREATE TABLE IF NOT EXISTS temple.{table_name}" in ddl


def test_sql_script_covers_all_orm_tables():
    sql_path = (
        Path(__file__).resolve().parent.parent
        / "scripts"
        / "sql"
        / "001_ensure_tables.sql"
    )
    sql = sql_path.read_text(encoding="utf-8")
    for table_name in init_db.expected_table_names():
        assert f"CREATE TABLE IF NOT EXISTS temple.{table_name}" in sql
    assert "ON CONFLICT (name) DO NOTHING" in sql
    assert "ON CONFLICT (code) DO NOTHING" in sql


def test_ensure_tables_sync_dry_run_only_inspects():
    fake_conn = MagicMock()
    existing_core = [
        "temples",
        "poojas",
        "bookings",
        "call_logs",
        "call_consents",
        "reviewers",
        "improvement_candidates",
        "improvement_events",
    ]
    missing_new = [
        "departments",
        "permissions",
        "department_permissions",
        "dashboard_users",
        "user_temple_access",
        "knowledge_documents",
        "knowledge_entries",
    ]
    with (
        patch.object(
            init_db,
            "inspect_schema_tables",
            return_value=(existing_core, missing_new),
        ),
        patch.object(Base.metadata, "create_all") as create_all_mock,
    ):
        report = init_db.ensure_tables_sync(fake_conn, dry_run=True)

    assert report.existing_tables == tuple(existing_core)
    assert len(report.missing_tables) == 7
    assert report.created_tables == ()
    create_all_mock.assert_not_called()
    fake_conn.execute.assert_not_called()


def test_ensure_tables_sync_creates_only_missing_tables_and_seeds():
    fake_conn = MagicMock()
    existing_core = [
        "temples",
        "poojas",
        "bookings",
        "call_logs",
        "call_consents",
        "reviewers",
        "improvement_candidates",
        "improvement_events",
    ]
    missing = [
        "departments",
        "permissions",
        "department_permissions",
        "dashboard_users",
        "user_temple_access",
        "knowledge_documents",
        "knowledge_entries",
    ]
    with (
        patch.object(
            init_db,
            "inspect_schema_tables",
            return_value=(existing_core, missing),
        ),
        patch.object(init_db, "_ensure_ddl_privilege") as priv_mock,
        patch.object(Base.metadata, "create_all") as create_all_mock,
        patch.object(init_db, "seed_rbac_defaults", return_value=(2, 13, 19)) as seed_mock,
    ):
        report = init_db.ensure_tables_sync(fake_conn, dry_run=False)

    priv_mock.assert_called_once_with(fake_conn, "temple")
    create_all_mock.assert_called_once()
    created_arg = [t.name for t in create_all_mock.call_args.kwargs["tables"]]
    assert set(created_arg) == set(missing)
    assert report.created_tables == tuple(created_arg)
    seed_mock.assert_called_once_with(fake_conn, schema="temple")
    assert (
        report.seeded_departments,
        report.seeded_permissions,
        report.seeded_department_permissions,
    ) == (2, 13, 19)


def test_ensure_tables_sync_skips_ddl_when_all_tables_exist():
    fake_conn = MagicMock()
    all_tables = init_db.expected_table_names()
    with (
        patch.object(
            init_db,
            "inspect_schema_tables",
            return_value=(all_tables, []),
        ),
        patch.object(init_db, "_ensure_ddl_privilege") as priv_mock,
        patch.object(Base.metadata, "create_all") as create_all_mock,
        patch.object(init_db, "seed_rbac_defaults", return_value=(0, 0, 0)),
    ):
        report = init_db.ensure_tables_sync(fake_conn, dry_run=False)

    priv_mock.assert_not_called()
    create_all_mock.assert_not_called()
    assert report.missing_tables == ()
    assert report.created_tables == ()


def test_migrator_database_url_fallback():
    s1 = Settings(PG_USER="temple_editor", PG_PASSWORD="p1")
    assert "temple_editor:p1@" in s1.migrator_database_url

    s2 = Settings(
        PG_USER="temple_editor",
        PG_PASSWORD="p1",
        PG_MIGRATOR_USER="temple_migrator",
        PG_MIGRATOR_PASSWORD="p2",
    )
    assert "temple_migrator:p2@" in s2.migrator_database_url


def test_migrate_sqlite_users_reads_sqlite_safely(tmp_path):
    sqlite_path = tmp_path / "auth.db"
    store = AuthUserStore(sqlite_path)
    store.create_user(
        username="admin_ainavilli",
        display_name="Ainavilli Admin",
        password="Password!1",
        role="temple_admin",
        temple_slugs=["ainavilli-siddhi-vinayaka"],
    )

    fake_conn = MagicMock()
    # First scalar: department_id -> 2, second scalar: RETURNING id -> 10
    fake_conn.execute.return_value.scalar.side_effect = [2, 10]
    migrated = init_db.migrate_sqlite_users(fake_conn, sqlite_path)
    assert migrated == 1
    assert fake_conn.execute.call_count == 3  # department lookup + insert user + insert temple access

    # Verify SQLite file wasn't altered
    with sqlite3.connect(sqlite_path) as sconn:
        cnt = sconn.execute("SELECT COUNT(*) FROM dashboard_users").fetchone()[0]
        assert cnt == 1


def test_cli_print_sql_exits_zero(capsys):
    rc = init_db_cli.main(["--print-sql"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "CREATE TABLE IF NOT EXISTS temple.departments" in out
    assert "CREATE TABLE IF NOT EXISTS temple.department_permissions" in out
    assert "CREATE TABLE IF NOT EXISTS temple.dashboard_users" in out
    assert "CREATE TABLE IF NOT EXISTS temple.knowledge_documents" in out
