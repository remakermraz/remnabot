from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AdminActionLog, User
from app.services.remnawave import RemnawaveClient


PAGE_SIZE = 8


@dataclass(slots=True)
class AdminUserPage:
    users: list[User]
    page: int
    pages: int
    total: int


class AdminUserService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.remnawave = RemnawaveClient()

    @staticmethod
    def _parse_dt(value: Any) -> datetime | None:
        if isinstance(value, datetime):
            dt = value
        elif isinstance(value, str) and value.strip():
            try:
                dt = datetime.fromisoformat(
                    value.strip().replace("Z", "+00:00")
                )
            except ValueError:
                return None
        else:
            return None

        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)

        return dt.astimezone(timezone.utc)

    @staticmethod
    def _status(remote: dict[str, Any] | None, local: User) -> str:
        now = datetime.now(timezone.utc)

        if remote:
            raw = str(remote.get("status") or "").upper()
            expire_at = AdminUserService._parse_dt(remote.get("expireAt"))

            if raw in ("DISABLED", "INACTIVE"):
                return "DISABLED"
            if expire_at is not None and expire_at <= now:
                return "EXPIRED"
            if raw in ("ACTIVE", "ENABLED"):
                return "ACTIVE"
            return raw or "UNKNOWN"

        if not local.is_active:
            return "DISABLED"

        expire_at = AdminUserService._parse_dt(local.expires_at)
        if expire_at is not None and expire_at <= now:
            return "EXPIRED"

        return "ACTIVE"

    async def list_users(
        self,
        *,
        page: int = 1,
        page_size: int = PAGE_SIZE,
    ) -> AdminUserPage:
        page = max(1, page)
        page_size = max(1, min(page_size, 20))

        total = int(
            await self.session.scalar(
                select(func.count()).select_from(User)
            )
            or 0
        )

        pages = max(1, (total + page_size - 1) // page_size)
        page = min(page, pages)

        result = await self.session.execute(
            select(User)
            .order_by(
                User.username.asc().nullslast(),
                User.id.asc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )

        return AdminUserPage(
            users=list(result.scalars().all()),
            page=page,
            pages=pages,
            total=total,
        )

    async def get_local_user(self, user_id: int) -> User | None:
        return await self.session.get(User, user_id)

    async def find_user(self, identifier: str) -> User | None:
        value = identifier.strip().lstrip("@")

        if not value:
            return None

        conditions = [
            func.lower(User.username) == value.lower(),
            User.remnawave_user_id == value,
        ]

        if value.isdigit():
            numeric = int(value)
            conditions.extend(
                (
                    User.id == numeric,
                    User.tg_user_id == numeric,
                )
            )

        result = await self.session.execute(
            select(User)
            .where(or_(*conditions))
            .limit(1)
        )

        return result.scalar_one_or_none()

    async def get_remote_user(
        self,
        local: User,
    ) -> dict[str, Any] | None:
        if not local.remnawave_user_id:
            return None

        return await self.remnawave.get_user_by_id(
            local.remnawave_user_id
        )

    async def get_card(self, user_id: int) -> dict[str, Any] | None:
        local = await self.get_local_user(user_id)

        if local is None:
            return None

        remote = None

        try:
            remote = await self.get_remote_user(local)
        except Exception:
            remote = None

        status = self._status(remote, local)

        expire_at = (
            self._parse_dt(remote.get("expireAt"))
            if remote
            else self._parse_dt(local.expires_at)
        )

        device_limit = (
            remote.get("hwidDeviceLimit")
            if remote
            else local.device_limit
        )

        devices: list[dict[str, Any]] = []

        if local.remnawave_user_id:
            try:
                devices = await self.remnawave.list_user_devices(
                    user_uuid=local.remnawave_user_id
                )
            except Exception:
                devices = []

        subscription_url = None
        if remote:
            value = remote.get("subscriptionUrl")
            if isinstance(value, str) and value.strip():
                subscription_url = value.strip()

        return {
            "local": local,
            "remote": remote,
            "status": status,
            "expire_at": expire_at,
            "device_limit": device_limit,
            "device_count": len(devices),
            "devices": devices,
            "subscription_url": subscription_url,
        }

    async def _audit(
        self,
        *,
        admin_tg_user_id: int,
        action: str,
        target_user: User,
        details: str | None = None,
    ) -> None:
        self.session.add(
            AdminActionLog(
                admin_tg_user_id=admin_tg_user_id,
                action=action,
                target_user_id=target_user.id,
                details=details,
            )
        )

    async def set_active(
        self,
        *,
        user_id: int,
        is_active: bool,
        admin_tg_user_id: int,
    ) -> dict[str, Any]:
        local = await self.get_local_user(user_id)

        if local is None:
            raise ValueError("Пользователь не найден")

        if not local.remnawave_user_id:
            raise ValueError("Пользователь не привязан к Remnawave")

        remote = await self.remnawave.set_user_active(
            local.remnawave_user_id,
            is_active,
        )

        local.is_active = is_active

        await self._audit(
            admin_tg_user_id=admin_tg_user_id,
            action="user_enable" if is_active else "user_disable",
            target_user=local,
        )

        await self.session.commit()
        return remote

    async def set_device_limit(
        self,
        *,
        user_id: int,
        limit: int,
        admin_tg_user_id: int,
    ) -> dict[str, Any]:
        if limit < 0 or limit > 100:
            raise ValueError("Некорректный лимит устройств")

        local = await self.get_local_user(user_id)

        if local is None:
            raise ValueError("Пользователь не найден")

        if not local.remnawave_user_id:
            raise ValueError("Пользователь не привязан к Remnawave")

        remote = await self.remnawave.set_user_device_limit(
            local.remnawave_user_id,
            limit,
        )

        local.device_limit = limit

        await self._audit(
            admin_tg_user_id=admin_tg_user_id,
            action="user_set_device_limit",
            target_user=local,
            details=f"device_limit={limit}",
        )

        await self.session.commit()
        return remote

    async def extend(
        self,
        *,
        user_id: int,
        days: int,
        admin_tg_user_id: int,
    ) -> datetime:
        if days <= 0 or days > 3650:
            raise ValueError("Некорректное количество дней")

        local = await self.get_local_user(user_id)

        if local is None:
            raise ValueError("Пользователь не найден")

        if not local.remnawave_user_id:
            raise ValueError("Пользователь не привязан к Remnawave")

        remote = await self.get_remote_user(local)

        remote_expire = (
            self._parse_dt(remote.get("expireAt"))
            if remote
            else None
        )

        local_expire = self._parse_dt(local.expires_at)
        now = datetime.now(timezone.utc)

        candidates = [
            value
            for value in (
                remote_expire,
                local_expire,
                now,
            )
            if value is not None
        ]

        base = max(candidates)
        expires_at = base + timedelta(days=days)

        await self.remnawave.set_user_expire_at(
            local.remnawave_user_id,
            expires_at.isoformat().replace("+00:00", "Z"),
        )

        # Если пользователь был отключён, продление само по себе
        # не включает его. Это отдельное административное действие.
        local.expires_at = expires_at

        await self._audit(
            admin_tg_user_id=admin_tg_user_id,
            action="user_extend",
            target_user=local,
            details=f"days={days}; expires_at={expires_at.isoformat()}",
        )

        await self.session.commit()
        return expires_at
