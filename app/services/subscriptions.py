from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repo import UserRepo
from app.services.remnawave import RemnawaveClient
from app.services.users import UserService


class SubscriptionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.user_repo = UserRepo(session)
        self.user_service = UserService(session)
        self.remnawave = RemnawaveClient()

    @staticmethod
    def _parse_remote_datetime(value: str | None) -> datetime | None:
        if not value:
            return None

        try:
            normalized = value.replace("Z", "+00:00")
            return datetime.fromisoformat(normalized)
        except Exception:
            return None

    @staticmethod
    def _to_utc_iso(dt: datetime) -> str:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt.isoformat()

    async def ensure_user_ready(
        self,
        *,
        tg_user_id: int,
        username: str | None,
        full_name: str | None,
    ):
        local_user, remote_user = await self.user_service.ensure_remnawave_user(
            tg_user_id=tg_user_id,
            username=username,
            full_name=full_name,
        )
        return local_user, remote_user

    async def get_subscription_url_for_tg_user(
        self,
        *,
        tg_user_id: int,
        username: str | None,
        full_name: str | None,
    ) -> str:
        local_user, remote_user = await self.ensure_user_ready(
            tg_user_id=tg_user_id,
            username=username,
            full_name=full_name,
        )

        remote_uuid = remote_user.get("uuid") or local_user.remnawave_user_id
        if not remote_uuid:
            raise ValueError("Не удалось определить пользователя Remnawave")

        subscription_url = await self.remnawave.get_subscription_url_for_user(remote_uuid)
        return subscription_url

    async def get_subscription_summary_for_tg_user(
        self,
        *,
        tg_user_id: int,
    ) -> dict:
        local_user = await self.user_repo.get_by_tg_id(tg_user_id)
        if not local_user or not local_user.remnawave_user_id:
            raise ValueError("Пользователь не найден")

        remote_user = await self.remnawave.get_user_by_uuid(local_user.remnawave_user_id)
        if remote_user is None:
            raise ValueError("Пользователь не найден в Remnawave")

        expire_at_raw = (
            remote_user.get("expireAt")
            or remote_user.get("expireDate")
            or remote_user.get("expiresAt")
        )
        expire_at = self._parse_remote_datetime(expire_at_raw)

        traffic_limit_bytes = remote_user.get("trafficLimitBytes")
        used_traffic = None

        try:
            traffic = await self.remnawave.get_user_total_traffic(local_user.remnawave_user_id)
            used_traffic = traffic.get("total_used_bytes")
        except Exception:
            used_traffic = None

        summary = {
            "username": remote_user.get("username") or local_user.username,
            "status": remote_user.get("status"),
            "expire_at": expire_at,
            "traffic_limit_bytes": traffic_limit_bytes,
            "used_traffic_bytes": used_traffic,
            "device_limit": remote_user.get("hwidDeviceLimit") or local_user.device_limit,
            "subscription_uuid": (
                remote_user.get("subscriptionUuid")
                or remote_user.get("subscriptionUUID")
                or local_user.subscription_uuid
            ),
            "short_uuid": remote_user.get("shortUuid") or remote_user.get("shortUUID"),
        }

        local_user.subscription_uuid = summary["subscription_uuid"] or local_user.subscription_uuid
        if traffic_limit_bytes is not None:
            local_user.traffic_limit_bytes = traffic_limit_bytes
        if summary["device_limit"] is not None:
            local_user.device_limit = summary["device_limit"]
        if expire_at is not None:
            local_user.expires_at = expire_at.replace(tzinfo=None) if expire_at.tzinfo else expire_at

        await self.session.commit()
        await self.session.refresh(local_user)

        return summary

    async def set_expire_at(
        self,
        *,
        user_id: int,
        expire_at: datetime,
    ):
        local_user = await self.user_repo.get_by_id(user_id)
        if not local_user or not local_user.remnawave_user_id:
            raise ValueError("Пользователь не найден")

        await self.remnawave.set_user_expire_at(
            local_user.remnawave_user_id,
            self._to_utc_iso(expire_at),
        )

        local_user.expires_at = expire_at.replace(tzinfo=None) if expire_at.tzinfo else expire_at
        await self.session.commit()
        await self.session.refresh(local_user)
        return local_user

    async def extend_subscription_days(
        self,
        *,
        user_id: int,
        days: int,
    ):
        if days <= 0:
            raise ValueError("Количество дней должно быть больше нуля")

        local_user = await self.user_repo.get_by_id(user_id)
        if not local_user or not local_user.remnawave_user_id:
            raise ValueError("Пользователь не найден")

        remote_user = await self.remnawave.get_user_by_uuid(local_user.remnawave_user_id)
        if remote_user is None:
            raise ValueError("Пользователь не найден в Remnawave")

        remote_expire_raw = (
            remote_user.get("expireAt")
            or remote_user.get("expireDate")
            or remote_user.get("expiresAt")
        )
        remote_expire = self._parse_remote_datetime(remote_expire_raw)

        now_utc = datetime.now(timezone.utc)

        if remote_expire is None:
            new_expire = now_utc + timedelta(days=days)
        else:
            base = remote_expire if remote_expire > now_utc else now_utc
            new_expire = base + timedelta(days=days)

        await self.remnawave.set_user_expire_at(
            local_user.remnawave_user_id,
            self._to_utc_iso(new_expire),
        )

        local_user.expires_at = new_expire.astimezone(timezone.utc).replace(tzinfo=None)
        await self.session.commit()
        await self.session.refresh(local_user)

        return {
            "user": local_user,
            "new_expire_at": new_expire,
        }

    async def set_traffic_limit(
        self,
        *,
        user_id: int,
        traffic_limit_bytes: int,
    ):
        if traffic_limit_bytes < 0:
            raise ValueError("Лимит трафика не может быть отрицательным")

        local_user = await self.user_repo.get_by_id(user_id)
        if not local_user or not local_user.remnawave_user_id:
            raise ValueError("Пользователь не найден")

        remote_user = await self.remnawave.set_user_traffic_limit(
            local_user.remnawave_user_id,
            traffic_limit_bytes,
        )

        local_user.traffic_limit_bytes = (
            remote_user.get("trafficLimitBytes")
            if remote_user.get("trafficLimitBytes") is not None
            else traffic_limit_bytes
        )

        await self.session.commit()
        await self.session.refresh(local_user)
        return local_user

    async def set_device_limit(
        self,
        *,
        user_id: int,
        device_limit: int,
    ):
        if device_limit < 0:
            raise ValueError("Лимит устройств не может быть отрицательным")

        local_user = await self.user_repo.get_by_id(user_id)
        if not local_user or not local_user.remnawave_user_id:
            raise ValueError("Пользователь не найден")

        remote_user = await self.remnawave.set_user_device_limit(
            local_user.remnawave_user_id,
            device_limit,
        )

        local_user.device_limit = (
            remote_user.get("hwidDeviceLimit")
            if remote_user.get("hwidDeviceLimit") is not None
            else device_limit
        )

        await self.session.commit()
        await self.session.refresh(local_user)
        return local_user

    async def set_active(
        self,
        *,
        user_id: int,
        is_active: bool,
    ):
        local_user = await self.user_repo.get_by_id(user_id)
        if not local_user or not local_user.remnawave_user_id:
            raise ValueError("Пользователь не найден")

        await self.remnawave.set_user_active(local_user.remnawave_user_id, is_active)

        local_user.is_active = is_active
        await self.session.commit()
        await self.session.refresh(local_user)
        return local_user