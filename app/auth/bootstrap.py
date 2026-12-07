"""Startup bootstrap for initial dashboard users from configuration."""

from __future__ import annotations

import json
import logging

from sqlalchemy.exc import SQLAlchemyError

from app.auth.store import AuthUserStore
from app.config import Settings
from app.db.session import get_write_session_factory
from app.repositories.rbac import RbacRepository

log = logging.getLogger("dashboard.auth")


def bootstrap_users(settings: Settings) -> None:
    """Bootstrap initial users into the SQLite store (when AUTH_BACKEND=sqlite)."""
    _ = settings.effective_session_secret
    if settings.auth_backend.lower() != "sqlite":
        return

    store = AuthUserStore(settings.resolved_auth_db_path)

    if (
        settings.auth_bootstrap_super_admin_user
        and settings.auth_bootstrap_super_admin_password
    ):
        created = store.ensure_user(
            username=settings.auth_bootstrap_super_admin_user,
            display_name="Super Admin",
            password=settings.auth_bootstrap_super_admin_password,
            role="super_admin",
        )
        if created:
            log.info(
                "bootstrapped sqlite super_admin user=%s",
                settings.auth_bootstrap_super_admin_user,
            )

    if settings.auth_bootstrap_users_json.strip():
        entries = json.loads(settings.auth_bootstrap_users_json)
        if not isinstance(entries, list):
            raise ValueError("AUTH_BOOTSTRAP_USERS_JSON must be a JSON array")
        for entry in entries:
            created = store.ensure_user(
                username=entry["username"],
                display_name=entry.get("display_name") or entry["username"],
                password=entry["password"],
                role=entry["role"],
                temple_slugs=entry.get("temple_slugs") or [],
            )
            if created:
                log.info(
                    "bootstrapped sqlite user=%s role=%s",
                    entry["username"],
                    entry["role"],
                )


async def bootstrap_users_pg(settings: Settings) -> None:
    """Bootstrap initial users into PostgreSQL (when AUTH_BACKEND=postgres)."""
    _ = settings.effective_session_secret
    if settings.auth_backend.lower() != "postgres":
        return
    if (
        not settings.auth_bootstrap_super_admin_user
        and not settings.auth_bootstrap_users_json.strip()
    ):
        return

    try:
        factory = get_write_session_factory()
        async with factory() as session:
            repo = RbacRepository(session)
            if (
                settings.auth_bootstrap_super_admin_user
                and settings.auth_bootstrap_super_admin_password
            ):
                created = await repo.ensure_user(
                    username=settings.auth_bootstrap_super_admin_user,
                    display_name="Super Admin",
                    password=settings.auth_bootstrap_super_admin_password,
                    department_name="super_admin",
                )
                if created:
                    log.info(
                        "bootstrapped pg super_admin user=%s",
                        settings.auth_bootstrap_super_admin_user,
                    )

            if settings.auth_bootstrap_users_json.strip():
                entries = json.loads(settings.auth_bootstrap_users_json)
                if not isinstance(entries, list):
                    raise ValueError("AUTH_BOOTSTRAP_USERS_JSON must be a JSON array")
                for entry in entries:
                    dept_name = entry.get("department") or entry["role"]
                    created = await repo.ensure_user(
                        username=entry["username"],
                        display_name=entry.get("display_name") or entry["username"],
                        password=entry["password"],
                        department_name=dept_name,
                        temple_slugs=entry.get("temple_slugs") or [],
                    )
                    if created:
                        log.info(
                            "bootstrapped pg user=%s department=%s",
                            entry["username"],
                            dept_name,
                        )
    except (SQLAlchemyError, OSError, ValueError) as exc:
        log.warning("pg user bootstrap skipped: %s: %s", type(exc).__name__, exc)
