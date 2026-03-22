from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.repo import UserRepo
from app.services.remnawave import RemnawaveClient


class UserService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.user_repo = UserRepo(session)
        self.remnawave = RemnawaveClient()

    @staticmethod
    def build_remnawave_username(
        tg_user_id: int,
        username: str | None = None,
    ) -> str:
        if username:
            normalized = username.strip().lstrip("@").replace(" ", "_")
            if normalized:
                return normalized
        return f"tg_{tg_user_id}"

    async def ensure_local_user(
        self,
        *,
        tg_user_id: int,
        username: str | None,
        full_name: str | None,
    ):
        return await self.user_repo.create_or_update_telegram_user(
            tg_user_id=tg_user_id,
            username=username,
            full_name=full_name,
        )

    async def _sync_local_fields_from_remote(
        self,
        *,
        local_user,
        remote_user: dict,
    ):
        local_user.remnawave_user_id = remote_user.get("uuid") or remote_user.get("id")
        local_user.subscription_uuid = (
            remote_user.get("subscriptionUuid")
            or remote_user.get("subscriptionUUID")
            or local_user.subscription_uuid
        )

        if remote_user.get("trafficLimitBytes") is not None:
            local_user.traffic_limit_bytes = remote_user.get("trafficLimitBytes")

        if remote_user.get("hwidDeviceLimit") is not None:
            local_user.device_limit = remote_user.get("hwidDeviceLimit")

        await self.session.commit()
        await self.session.refresh(local_user)
        return local_user

    async def _ensure_user_has_internal_squad(
        self,
        *,
        remote_user: dict,
        fallback_telegram_id: int | None = None,
        fallback_hwid_device_limit: int | None = None,
    ) -> dict:
        squad_uuid = settings.remnawave_internal_squad_uuid
        remote_uuid = remote_user.get("uuid") or remote_user.get("id")

        if not squad_uuid or not remote_uuid:
            return remote_user

        telegram_id = remote_user.get("telegramId")
        if telegram_id is None:
            telegram_id = fallback_telegram_id

        hwid_device_limit = remote_user.get("hwidDeviceLimit")
        if hwid_device_limit is None:
            hwid_device_limit = fallback_hwid_device_limit

        try:
            updated_user = await self.remnawave.update_user(
                uuid=remote_uuid,
                telegram_id=telegram_id,
                hwid_device_limit=hwid_device_limit,
                active_internal_squads=[squad_uuid],
            )
            return updated_user or remote_user
        except Exception:
            return remote_user

    async def ensure_remnawave_user(
        self,
        *,
        tg_user_id: int,
        username: str | None,
        full_name: str | None = None,
        traffic_limit_bytes: int | None = None,
        expire_at: str | None = None,
        hwid_device_limit: int | None = None,
    ):
        local_user = await self.ensure_local_user(
            tg_user_id=tg_user_id,
            username=username,
            full_name=full_name,
        )

        remote_user = None

        if local_user.remnawave_user_id:
            remote_user = await self.remnawave.get_user_by_uuid(local_user.remnawave_user_id)

            if remote_user is None:
                local_user.remnawave_user_id = None
                local_user.subscription_uuid = None
                await self.session.commit()
                await self.session.refresh(local_user)
            else:
                remote_user = await self._ensure_user_has_internal_squad(
                    remote_user=remote_user,
                    fallback_telegram_id=tg_user_id,
                    fallback_hwid_device_limit=hwid_device_limit,
                )
                local_user = await self._sync_local_fields_from_remote(
                    local_user=local_user,
                    remote_user=remote_user,
                )
                return local_user, remote_user

        remote_user = await self.remnawave.find_user(telegram_id=tg_user_id)

        if remote_user is None:
            remote_user = await self.remnawave.create_user(
                username=self.build_remnawave_username(
                    tg_user_id=tg_user_id,
                    username=username,
                ),
                telegram_id=tg_user_id,
                description=full_name,
                traffic_limit_bytes=traffic_limit_bytes,
                expire_at=expire_at,
                hwid_device_limit=hwid_device_limit,
            )

        remote_user = await self._ensure_user_has_internal_squad(
            remote_user=remote_user,
            fallback_telegram_id=tg_user_id,
            fallback_hwid_device_limit=hwid_device_limit,
        )

        local_user = await self._sync_local_fields_from_remote(
            local_user=local_user,
            remote_user=remote_user,
        )

        return local_user, remote_user

    async def get_local_user_with_remote(
        self,
        *,
        tg_user_id: int,
    ):
        local_user = await self.user_repo.get_by_tg_id(tg_user_id)
        if not local_user:
            return None, None

        remote_user = None
        if local_user.remnawave_user_id:
            remote_user = await self.remnawave.get_user_by_uuid(local_user.remnawave_user_id)

        return local_user, remote_user

    async def sync_local_user_from_remote(
        self,
        *,
        tg_user_id: int,
    ):
        local_user = await self.user_repo.get_by_tg_id(tg_user_id)
        if not local_user or not local_user.remnawave_user_id:
            return None

        remote_user = await self.remnawave.get_user_by_uuid(local_user.remnawave_user_id)
        if remote_user is None:
            return local_user

        remote_user = await self._ensure_user_has_internal_squad(
            remote_user=remote_user,
            fallback_telegram_id=tg_user_id,
            fallback_hwid_device_limit=local_user.device_limit,
        )

        local_user = await self._sync_local_fields_from_remote(
            local_user=local_user,
            remote_user=remote_user,
        )

        return local_user

    async def get_total_traffic_for_user(
        self,
        *,
        tg_user_id: int,
    ) -> dict | None:
        local_user = await self.user_repo.get_by_tg_id(tg_user_id)
        if not local_user or not local_user.remnawave_user_id:
            return None

        try:
            return await self.remnawave.get_user_total_traffic(local_user.remnawave_user_id)
        except Exception:
            return None

    async def delete_user_everywhere(
        self,
        *,
        tg_user_id: int,
    ) -> bool:
        local_user = await self.user_repo.get_by_tg_id(tg_user_id)
        if not local_user:
            return False

        if local_user.remnawave_user_id:
            await self.remnawave.delete_user(local_user.remnawave_user_id)

        await self.user_repo.delete_user(local_user)
        return True