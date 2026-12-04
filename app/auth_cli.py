"""CLI for managing dashboard users and roles in the local auth store."""

from __future__ import annotations

import argparse
import getpass
import sys

from app.auth.store import AuthUserStore, VALID_ROLES
from app.config import get_settings


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage Telugu Voice Agent Dashboard users")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="List dashboard users")
    p_list.set_defaults(cmd="list")

    p_create = sub.add_parser("create-user", help="Create a dashboard user")
    p_create.add_argument("--username", required=True)
    p_create.add_argument("--display-name", default="")
    p_create.add_argument("--role", required=True, choices=VALID_ROLES)
    p_create.add_argument(
        "--temples",
        default="",
        help="Comma-separated temple slugs for temple_admin (e.g. ainavilli-siddhi-vinayaka)",
    )
    p_create.add_argument("--password", default="")

    p_pw = sub.add_parser("set-password", help="Reset a user's password")
    p_pw.add_argument("--username", required=True)
    p_pw.add_argument("--password", default="")

    p_active = sub.add_parser("set-active", help="Enable or disable a user")
    p_active.add_argument("--username", required=True)
    p_active.add_argument("--active", required=True, choices=("true", "false"))

    args = parser.parse_args()
    settings = get_settings()
    store = AuthUserStore(settings.resolved_auth_db_path)

    if args.cmd == "list":
        for u in store.list_users():
            print(
                f"id={u.id} username={u.username} role={u.role} "
                f"temples={list(u.temple_slugs)} active={u.active}"
            )
        return 0

    if args.cmd == "create-user":
        pw = args.password or getpass.getpass("Password (min 8 chars): ")
        slugs = [s.strip() for s in args.temples.split(",") if s.strip()]
        user = store.create_user(
            username=args.username,
            display_name=args.display_name or args.username,
            password=pw,
            role=args.role,
            temple_slugs=slugs,
        )
        print(f"Created user id={user.id} username={user.username} role={user.role}")
        return 0

    if args.cmd == "set-password":
        user = store.get_by_username(args.username)
        if user is None:
            print(f"User not found: {args.username}", file=sys.stderr)
            return 1
        pw = args.password or getpass.getpass("New password (min 8 chars): ")
        store.update_user(user.id, password=pw)
        print(f"Password updated for {user.username}")
        return 0

    if args.cmd == "set-active":
        user = store.get_by_username(args.username)
        if user is None:
            print(f"User not found: {args.username}", file=sys.stderr)
            return 1
        store.update_user(user.id, active=(args.active == "true"))
        print(f"Set active={args.active} for {user.username}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
