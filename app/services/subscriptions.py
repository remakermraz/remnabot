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
    def _parse_remote_datetime(
        value: str | datetime | None,
    ) -> datetime | None:
        if value is None:
            return None

        if isinstance(value, datetime):
            dt = value
        else:
            try:
                dt = datetime.fromisoformat(
                    value.replace("Z", "+00:00")
                )
            except (TypeError, ValueError):
                return None

        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)

        return dt.astimezone(timezone.utc)

    @staticmethod
    def _to_utc_iso(dt: datetime) -> str:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)

        return dt.isoformat().replace("+00:00", "Z")

    @staticmethod
    def _normalize_status(
        status: str | None,
        expire_at: datetime | None,
    ) -> str:
        """
        Нормализует состояние подписки.

        Приоритет:
        1. DISABLED/INACTIVE — административно отключена.
        2. Нет срока — подписка ещё не активирована.
        3. Срок прошёл — истекла.
        4. ACTIVE/ENABLED — активна.
        """
        normalized = (status or "").upper()
        now = datetime.now(timezone.utc)

        if normalized in ("DISABLED", "INACTIVE"):
            return "DISABLED"

        if expire_at is None:
            return "NOT_ACTIVATED"

        if expire_at <= now:
            return "EXPIRED"

        if normalized in ("ACTIVE", "ENABLED"):
            return "ACTIVE"

        if normalized == "LIMITED":
            return "LIMITED"

        return normalized or "UNKNOWN"

    @staticmethod
    def _days_left(
        expire_at: datetime | None,
    ) -> int | None:
        if expire_at is None:
            return None

        now = datetime.now(timezone.utc)

        if expire_at <= now:
            return 0

        delta = expire_at - now

        # Округляем вверх.
        return max(
            1,
            (delta.days + (1 if delta.seconds else 0)),
        )

    async def ensure_user_ready(
        self,
        *,
        tg_user_id: int,
        username: str | None,
        full_name: str | None,
    ):
        """
        Находит существующего пользователя Remnawave по Telegram ID
        либо создаёт его только если такого пользователя действительно нет.

        Одновременно создаёт/обновляет локальную запись PostgreSQL.
        """
        local_user, remote_user = (
            await self.user_service.ensure_remnawave_user(
                tg_user_id=tg_user_id,
                username=username,
                full_name=full_name,
            )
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

        remote_uuid = (
            remote_user.get("uuid")
            or remote_user.get("id")
            or local_user.remnawave_user_id
        )

        if not remote_uuid:
            raise ValueError(
                "Не удалось определить пользователя Remnawave"
            )

        return await self.remnawave.get_subscription_url_for_user(
            remote_uuid
        )

    async def get_subscription_summary_for_tg_user(
        self,
        *,
        tg_user_id: int,
        username: str | None = None,
        full_name: str | None = None,
    ) -> dict:
        """
        Remnawave является источником истины для:
        - статуса;
        - срока;
        - лимита устройств;
        - subscription UUID.

        Никакой bandwidth API здесь больше не используется.
        """

        local_user = await self.user_repo.get_by_tg_id(
            tg_user_id
        )

        remote_user = None

        # Если локальная связь уже существует — используем UUID.
        if local_user and local_user.remnawave_user_id:
            remote_user = await self.remnawave.get_user_by_uuid(
                local_user.remnawave_user_id
            )

        # Локальной связи нет или remote user исчез:
        # пытаемся найти существующий аккаунт по Telegram ID.
        if remote_user is None:
            remote_user = await self.remnawave.find_user(
                telegram_id=tg_user_id
            )

        # Если нашли существующий аккаунт — создаём/обновляем
        # только локальную запись, НЕ создавая второй VPN account.
        if remote_user is not None:
            if local_user is None:
                local_user = (
                    await self.user_service.ensure_local_user(
                        tg_user_id=tg_user_id,
                        username=username,
                        full_name=full_name,
                    )
                )

            local_user = (
                await self.user_service._sync_local_fields_from_remote(
                    local_user=local_user,
                    remote_user=remote_user,
                )
            )

        if local_user is None or remote_user is None:
            raise ValueError(
                "Аккаунт не найден. Обратитесь в поддержку."
            )

        expire_at_raw = (
            remote_user.get("expireAt")
            or remote_user.get("expireDate")
            or remote_user.get("expiresAt")
        )

        expire_at = self._parse_remote_datetime(
            expire_at_raw
        )

        raw_status = remote_user.get("status")

        status = self._normalize_status(
            raw_status,
            expire_at,
        )

        device_limit = remote_user.get(
            "hwidDeviceLimit"
        )

        if device_limit is None:
            device_limit = local_user.device_limit

        subscription_uuid = (
            remote_user.get("subscriptionUuid")
            or remote_user.get("subscriptionUUID")
            or local_user.subscription_uuid
        )

        short_uuid = (
            remote_user.get("shortUuid")
            or remote_user.get("shortUUID")
        )

        remote_uuid = (
            remote_user.get("uuid")
            or remote_user.get("id")
            or local_user.remnawave_user_id
        )

        summary = {
            "username": (
                remote_user.get("username")
                or local_user.username
            ),
            "status": status,
            "raw_status": raw_status,
            "expire_at": expire_at,
            "days_left": self._days_left(expire_at),
            "device_limit": device_limit,
            "subscription_uuid": subscription_uuid,
            "short_uuid": short_uuid,
            "remnawave_user_id": remote_uuid,
            "traffic": "unlimited",
        }

        # Legacy-поля пока синхронизируем,
        # чтобы старая часть бота продолжала работать.
        local_user.subscription_uuid = (
            subscription_uuid
            or local_user.subscription_uuid
        )

        if device_limit is not None:
            local_user.device_limit = device_limit

        if expire_at is not None:
            local_user.expires_at = expire_at

        local_user.is_active = (
            status == "ACTIVE"
        )

        await self.session.commit()
        await self.session.refresh(
            local_user
        )

        return summary

    async def set_expire_at(
        self,
        *,
        user_id: int,
        expire_at: datetime,
    ):
        local_user = await self.user_repo.get_by_id(
            user_id
        )

        if not local_user or not local_user.remnawave_user_id:
            raise ValueError(
                "Пользователь не найден"
            )

        await self.remnawave.set_user_expire_at(
            local_user.remnawave_user_id,
            self._to_utc_iso(expire_at),
        )

        normalized = self._parse_remote_datetime(
            expire_at
        )

        local_user.expires_at = normalized

        await self.session.commit()
        await self.session.refresh(
            local_user
        )

        return local_user

    async def extend_subscription_days(
        self,
        *,
        user_id: int,
        days: int,
    ):
        if days <= 0:
            raise ValueError(
                "Количество дней должно быть больше нуля"
            )

        local_user = await self.user_repo.get_by_id(
            user_id
        )

        if not local_user or not local_user.remnawave_user_id:
            raise ValueError(
                "Пользователь не найден"
            )

        remote_user = await self.remnawave.get_user_by_uuid(
            local_user.remnawave_user_id
        )

        if remote_user is None:
            raise ValueError(
                "Пользователь не найден в Remnawave"
            )

        remote_expire_raw = (
            remote_user.get("expireAt")
            or remote_user.get("expireDate")
            or remote_user.get("expiresAt")
        )

        remote_expire = self._parse_remote_datetime(
            remote_expire_raw
        )

        now_utc = datetime.now(timezone.utc)

        if remote_expire is None:
            base = now_utc
        else:
            base = (
                remote_expire
                if remote_expire > now_utc
                else now_utc
            )

        new_expire = (
            base + timedelta(days=days)
        )

        await self.remnawave.set_user_expire_at(
            local_user.remnawave_user_id,
            self._to_utc_iso(new_expire),
        )

        local_user.expires_at = new_expire

        await self.session.commit()
        await self.session.refresh(
            local_user
        )

        return {
            "user": local_user,
            "new_expire_at": new_expire,
        }

    async def set_device_limit(
        self,
        *,
        user_id: int,
        device_limit: int,
    ):
        if device_limit < 0:
            raise ValueError(
                "Лимит устройств не может быть отрицательным"
            )

        local_user = await self.user_repo.get_by_id(
            user_id
        )

        if not local_user or not local_user.remnawave_user_id:
            raise ValueError(
                "Пользователь не найден"
            )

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
        await self.session.refresh(
            local_user
        )

        return local_user

    async def set_active(
        self,
        *,
        user_id: int,
        is_active: bool,
    ):
        local_user = await self.user_repo.get_by_id(
            user_id
        )

        if not local_user or not local_user.remnawave_user_id:
            raise ValueError(
                "Пользователь не найден"
            )

        await self.remnawave.set_user_active(
            local_user.remnawave_user_id,
            is_active,
        )

        local_user.is_active = is_active

        await self.session.commit()
        await self.session.refresh(
            local_user
        )

        return local_user
