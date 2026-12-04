"""Startup bootstrap for initial dashboard users from configuration."""

from __future__ import annotations

import json
import logging

from app.auth.store import AuthUserStore
from app.config import Settings

log = logging.getLogger("dashboard.auth")


def bootstrap_users(settings: Settings) -> None:
    # Validate session secret requirements at startup (fails closed in production).
    _ = settings.effective_session_secret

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
                "bootstrapped super_admin user=%s",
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
                    "bootstrapped user=%s role=%s",
                    entry["username"],
                    entry["role"],
                )
