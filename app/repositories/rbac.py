"""PostgreSQL repository for departments, permissions, and dashboard users."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import hash_password, verify_password
from app.db.models import (
    DashboardUser,
    Department,
    DepartmentPermission,
    Permission,
    Temple,
    UserTempleAccess,
)
from app.schemas.dashboard import DashboardUserItem, DepartmentItem, PermissionItem


class RbacNotFoundError(LookupError):
    """Raised when a requested department, permission, temple, or user does not exist."""


class RbacConflictError(ValueError):
    """Raised on duplicate username/department name or invalid state transition."""


class RbacValidationError(ValueError):
    """Raised when input violates business rules."""


@dataclass(frozen=True)
class PgAuthRecord:
    id: int
    username: str
    display_name: str
    email: str | None
    department_id: int
    department_name: str
    department_display_name: str
    all_temples: bool
    temple_slugs: tuple[str, ...]
    permissions: frozenset[str]
    active: bool


class RbacRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_permissions(self) -> list[PermissionItem]:
        rows = (
            await self.session.execute(
                select(Permission).order_by(Permission.resource, Permission.action)
            )
        ).scalars().all()
        return [PermissionItem.model_validate(p) for p in rows]

    async def _resolve_permission_ids(self, codes: list[str]) -> list[int]:
        cleaned = sorted({c.strip() for c in codes if c.strip()})
        if not cleaned:
            return []
        rows = (
            await self.session.execute(
                select(Permission).where(Permission.code.in_(cleaned))
            )
        ).scalars().all()
        found = {p.code: p.id for p in rows}
        missing = [c for c in cleaned if c not in found]
        if missing:
            raise RbacValidationError(
                f"unknown permission code(s): {', '.join(missing)}"
            )
        return [found[c] for c in cleaned]

    async def _department_permissions_map(
        self, dept_ids: list[int]
    ) -> dict[int, list[str]]:
        if not dept_ids:
            return {}
        stmt = (
            select(DepartmentPermission.department_id, Permission.code)
            .join(Permission, Permission.id == DepartmentPermission.permission_id)
            .where(DepartmentPermission.department_id.in_(dept_ids))
            .order_by(Permission.code)
        )
        mapping: dict[int, list[str]] = {did: [] for did in dept_ids}
        for dept_id, code in (await self.session.execute(stmt)).all():
            mapping.setdefault(int(dept_id), []).append(str(code))
        return mapping

    async def _department_user_counts(self, dept_ids: list[int]) -> dict[int, int]:
        if not dept_ids:
            return {}
        stmt = (
            select(DashboardUser.department_id, func.count(DashboardUser.id))
            .where(DashboardUser.department_id.in_(dept_ids))
            .group_by(DashboardUser.department_id)
        )
        return {
            int(did): int(cnt) for did, cnt in (await self.session.execute(stmt)).all()
        }

    async def list_departments(self) -> list[DepartmentItem]:
        depts = (
            await self.session.execute(
                select(Department).order_by(Department.is_system.desc(), Department.name)
            )
        ).scalars().all()
        ids = [d.id for d in depts]
        perms_map = await self._department_permissions_map(ids)
        counts_map = await self._department_user_counts(ids)
        return [
            DepartmentItem(
                id=d.id,
                name=d.name,
                display_name=d.display_name,
                description=d.description,
                all_temples=d.all_temples,
                is_system=d.is_system,
                active=d.active,
                permissions=perms_map.get(d.id, []),
                user_count=counts_map.get(d.id, 0),
                created_at=d.created_at,
                updated_at=d.updated_at,
            )
            for d in depts
        ]

    async def get_department(self, department_id: int) -> DepartmentItem | None:
        dept = await self.session.get(Department, department_id)
        if dept is None:
            return None
        perms_map = await self._department_permissions_map([dept.id])
        counts_map = await self._department_user_counts([dept.id])
        return DepartmentItem(
            id=dept.id,
            name=dept.name,
            display_name=dept.display_name,
            description=dept.description,
            all_temples=dept.all_temples,
            is_system=dept.is_system,
            active=dept.active,
            permissions=perms_map.get(dept.id, []),
            user_count=counts_map.get(dept.id, 0),
            created_at=dept.created_at,
            updated_at=dept.updated_at,
        )

    async def create_department(
        self,
        *,
        name: str,
        display_name: str,
        description: str | None,
        all_temples: bool,
        permission_codes: list[str],
    ) -> DepartmentItem:
        norm = name.strip().lower()
        existing = await self.session.scalar(
            select(Department.id).where(Department.name == norm)
        )
        if existing is not None:
            raise RbacConflictError(f"department '{norm}' already exists")

        perm_ids = await self._resolve_permission_ids(permission_codes)
        dept = Department(
            name=norm,
            display_name=display_name.strip(),
            description=description.strip() if description else None,
            all_temples=all_temples,
            is_system=False,
            active=True,
        )
        self.session.add(dept)
        await self.session.flush()

        for pid in perm_ids:
            self.session.add(
                DepartmentPermission(department_id=dept.id, permission_id=pid)
            )
        await self.session.commit()
        await self.session.refresh(dept)
        item = await self.get_department(dept.id)
        assert item is not None
        return item

    async def update_department(
        self,
        department_id: int,
        *,
        display_name: str | None = None,
        description: str | None = None,
        all_temples: bool | None = None,
        active: bool | None = None,
        permission_codes: list[str] | None = None,
    ) -> DepartmentItem | None:
        dept = await self.session.get(Department, department_id)
        if dept is None:
            return None

        if dept.name == "super_admin":
            if active is False:
                raise RbacValidationError("cannot deactivate system super_admin department")
            if permission_codes is not None:
                required = {"users:manage", "departments:manage"}
                if not required.issubset({c.strip() for c in permission_codes}):
                    raise RbacValidationError(
                        "super_admin department must retain users:manage and departments:manage"
                    )

        if display_name is not None:
            dept.display_name = display_name.strip()
        if description is not None:
            dept.description = description.strip() or None
        if all_temples is not None:
            dept.all_temples = all_temples
        if active is not None:
            dept.active = active
        dept.updated_at = datetime.now(UTC)

        if permission_codes is not None:
            perm_ids = await self._resolve_permission_ids(permission_codes)
            await self.session.execute(
                delete(DepartmentPermission).where(
                    DepartmentPermission.department_id == dept.id
                )
            )
            for pid in perm_ids:
                self.session.add(
                    DepartmentPermission(department_id=dept.id, permission_id=pid)
                )

        await self.session.commit()
        return await self.get_department(dept.id)

    async def _resolve_department(
        self,
        *,
        department_id: int | None = None,
        department_name: str | None = None,
    ) -> Department:
        dept: Department | None = None
        if department_id is not None:
            dept = await self.session.get(Department, department_id)
        elif department_name is not None:
            norm = department_name.strip().lower()
            dept = await self.session.scalar(
                select(Department).where(Department.name == norm)
            )
        else:
            raise RbacValidationError("department_id or department is required")

        if dept is None:
            raise RbacNotFoundError("department not found")
        if not dept.active:
            raise RbacValidationError(f"department '{dept.name}' is inactive")
        return dept

    async def _resolve_temple_ids(self, slugs: list[str]) -> list[int]:
        cleaned = sorted({s.strip().lower() for s in slugs if s.strip()})
        if not cleaned:
            return []
        rows = (
            await self.session.execute(
                select(Temple.id, Temple.slug).where(Temple.slug.in_(cleaned))
            )
        ).all()
        found = {str(slug): int(tid) for tid, slug in rows}
        missing = [s for s in cleaned if s not in found]
        if missing:
            raise RbacValidationError(
                f"unknown temple slug(s): {', '.join(missing)}"
            )
        return [found[s] for s in cleaned]

    async def _user_temple_slugs_map(
        self, user_ids: list[int]
    ) -> dict[int, list[str]]:
        if not user_ids:
            return {}
        stmt = (
            select(UserTempleAccess.user_id, Temple.slug)
            .join(Temple, Temple.id == UserTempleAccess.temple_id)
            .where(UserTempleAccess.user_id.in_(user_ids))
            .order_by(Temple.slug)
        )
        mapping: dict[int, list[str]] = {uid: [] for uid in user_ids}
        for uid, slug in (await self.session.execute(stmt)).all():
            mapping.setdefault(int(uid), []).append(str(slug))
        return mapping

    async def _build_user_items(
        self, rows: list[tuple[DashboardUser, Department]]
    ) -> list[DashboardUserItem]:
        if not rows:
            return []
        user_ids = [u.id for u, _ in rows]
        dept_ids = list({d.id for _, d in rows})
        slugs_map = await self._user_temple_slugs_map(user_ids)
        perms_map = await self._department_permissions_map(dept_ids)
        items: list[DashboardUserItem] = []
        for u, d in rows:
            slugs = [] if d.all_temples else slugs_map.get(u.id, [])
            items.append(
                DashboardUserItem(
                    id=u.id,
                    username=u.username,
                    display_name=u.display_name,
                    email=u.email,
                    role=d.name,
                    department_id=d.id,
                    department_name=d.name,
                    department_display_name=d.display_name,
                    all_temples=d.all_temples,
                    temple_slugs=slugs,
                    permissions=perms_map.get(d.id, []),
                    active=u.active,
                    last_login_at=u.last_login_at,
                    created_at=u.created_at,
                    updated_at=u.updated_at,
                )
            )
        return items

    async def list_users(self) -> list[DashboardUserItem]:
        stmt = (
            select(DashboardUser, Department)
            .join(Department, Department.id == DashboardUser.department_id)
            .order_by(Department.name, DashboardUser.username)
        )
        rows = (await self.session.execute(stmt)).all()
        return await self._build_user_items([(u, d) for u, d in rows])

    async def get_user_item(self, user_id: int) -> DashboardUserItem | None:
        stmt = (
            select(DashboardUser, Department)
            .join(Department, Department.id == DashboardUser.department_id)
            .where(DashboardUser.id == user_id)
        )
        row = (await self.session.execute(stmt)).one_or_none()
        if row is None:
            return None
        return (await self._build_user_items([(row[0], row[1])]))[0]

    async def get_auth_record_by_id(self, user_id: int) -> PgAuthRecord | None:
        stmt = (
            select(DashboardUser, Department)
            .join(Department, Department.id == DashboardUser.department_id)
            .where(DashboardUser.id == user_id)
        )
        row = (await self.session.execute(stmt)).one_or_none()
        if row is None:
            return None
        user, dept = row
        if not user.active or not dept.active:
            return None
        perms_map = await self._department_permissions_map([dept.id])
        slugs_map = await self._user_temple_slugs_map([user.id])
        slugs = () if dept.all_temples else tuple(slugs_map.get(user.id, []))
        return PgAuthRecord(
            id=user.id,
            username=user.username,
            display_name=user.display_name,
            email=user.email,
            department_id=dept.id,
            department_name=dept.name,
            department_display_name=dept.display_name,
            all_temples=dept.all_temples,
            temple_slugs=slugs,
            permissions=frozenset(perms_map.get(dept.id, [])),
            active=user.active,
        )

    async def authenticate(
        self, username: str, password: str
    ) -> PgAuthRecord | None:
        norm = username.strip().lower()
        stmt = (
            select(DashboardUser, Department)
            .join(Department, Department.id == DashboardUser.department_id)
            .where(DashboardUser.username == norm)
        )
        row = (await self.session.execute(stmt)).one_or_none()
        if row is None:
            return None
        user, dept = row
        if not user.active or not dept.active:
            return None
        if not verify_password(password, user.password_hash):
            return None
        user.last_login_at = datetime.now(UTC)
        await self.session.commit()
        return await self.get_auth_record_by_id(user.id)

    async def create_user(
        self,
        *,
        username: str,
        display_name: str,
        password: str,
        email: str | None = None,
        department_id: int | None = None,
        department_name: str | None = None,
        temple_slugs: list[str] | None = None,
        active: bool = True,
    ) -> DashboardUserItem:
        norm = username.strip().lower()
        if len(norm) < 3:
            raise RbacValidationError("username must be at least 3 characters")

        existing = await self.session.scalar(
            select(DashboardUser.id).where(DashboardUser.username == norm)
        )
        if existing is not None:
            raise RbacConflictError("username already exists")

        dept = await self._resolve_department(
            department_id=department_id, department_name=department_name
        )
        temple_ids: list[int] = []
        if not dept.all_temples:
            temple_ids = await self._resolve_temple_ids(temple_slugs or [])
            if not temple_ids:
                raise RbacValidationError(
                    f"department '{dept.name}' requires at least one temple_slug"
                )

        user = DashboardUser(
            username=norm,
            display_name=display_name.strip() or norm,
            email=email.strip() if email else None,
            password_hash=hash_password(password),
            department_id=dept.id,
            active=active,
        )
        self.session.add(user)
        await self.session.flush()

        for tid in temple_ids:
            self.session.add(UserTempleAccess(user_id=user.id, temple_id=tid))
        await self.session.commit()

        created = await self.get_user_item(user.id)
        assert created is not None
        return created

    async def update_user(
        self,
        user_id: int,
        *,
        display_name: str | None = None,
        email: str | None = None,
        department_id: int | None = None,
        department_name: str | None = None,
        temple_slugs: list[str] | None = None,
        active: bool | None = None,
        password: str | None = None,
    ) -> DashboardUserItem | None:
        user = await self.session.get(DashboardUser, user_id)
        if user is None:
            return None

        if department_id is not None or department_name is not None:
            dept = await self._resolve_department(
                department_id=department_id, department_name=department_name
            )
            user.department_id = dept.id
        else:
            dept = await self.session.get(Department, user.department_id)
            assert dept is not None

        if display_name is not None:
            user.display_name = display_name.strip()
        if email is not None:
            user.email = email.strip() or None
        if active is not None:
            user.active = active
        if password is not None:
            user.password_hash = hash_password(password)
        user.updated_at = datetime.now(UTC)

        if dept.all_temples:
            await self.session.execute(
                delete(UserTempleAccess).where(UserTempleAccess.user_id == user.id)
            )
        elif temple_slugs is not None:
            temple_ids = await self._resolve_temple_ids(temple_slugs)
            if not temple_ids:
                raise RbacValidationError(
                    f"department '{dept.name}' requires at least one temple_slug"
                )
            await self.session.execute(
                delete(UserTempleAccess).where(UserTempleAccess.user_id == user.id)
            )
            for tid in temple_ids:
                self.session.add(UserTempleAccess(user_id=user.id, temple_id=tid))
        else:
            existing_count = await self.session.scalar(
                select(func.count())
                .select_from(UserTempleAccess)
                .where(UserTempleAccess.user_id == user.id)
            )
            if not existing_count:
                raise RbacValidationError(
                    f"department '{dept.name}' requires at least one temple_slug"
                )

        await self.session.commit()
        return await self.get_user_item(user.id)

    async def ensure_user(
        self,
        *,
        username: str,
        display_name: str,
        password: str,
        department_name: str,
        temple_slugs: list[str] | None = None,
    ) -> bool:
        """Create user in PostgreSQL only if username does not already exist."""
        norm = username.strip().lower()
        existing = await self.session.scalar(
            select(DashboardUser.id).where(DashboardUser.username == norm)
        )
        if existing is not None:
            return False
        await self.create_user(
            username=norm,
            display_name=display_name,
            password=password,
            department_name=department_name,
            temple_slugs=temple_slugs,
        )
        return True
