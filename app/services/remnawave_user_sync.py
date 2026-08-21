from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.services.remnawave import RemnawaveClient


@dataclass(slots=True)
class UserSyncResult:
    remnawave_total: int = 0
    with_telegram_id: int = 0
    without_telegram_id: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    conflicts: int = 0
    errors: int = 0

    @property
    def processed(self) -> int:
        return (
            self.created
            + self.updated
            + self.unchanged
            + self.conflicts
            + self.errors
        )


class RemnawaveUserSyncService:
    """
    Односторонняя синхронизация:
        Remnawave -> PostgreSQL users

    В PostgreSQL импортируются только пользователи, у которых в Remnawave
    заполнен telegramId.

    Важно:
    - существующие локальные Telegram username/full_name не затираются
      данными Remnawave;
    - локальные пользователи не удаляются, если пропали из Remnawave;
    - numeric Remnawave id хранится строкой в users.remnawave_user_id.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.remnawave = RemnawaveClient()

    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        if not isinstance(value, str) or not value.strip():
            return None

        try:
            dt = datetime.fromisoformat(
                value.strip().replace("Z", "+00:00")
            )
        except ValueError:
            return None

        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)

        return dt.astimezone(timezone.utc)

    @staticmethod
    def _extract_items(
        payload: Any,
        *keys: str,
    ) -> list[dict[str, Any]]:
        if isinstance(payload, list):
            return [
                item
                for item in payload
                if isinstance(item, dict)
            ]

        if not isinstance(payload, dict):
            return []

        for key in keys:
            value = payload.get(key)

            if isinstance(value, list):
                return [
                    item
                    for item in value
                    if isinstance(item, dict)
                ]

            if isinstance(value, dict):
                for nested_key in keys:
                    nested = value.get(nested_key)

                    if isinstance(nested, list):
                        return [
                            item
                            for item in nested
                            if isinstance(item, dict)
                        ]

        return []

    async def _load_all_remote_users(
        self,
    ) -> tuple[list[dict[str, Any]], int]:
        start = 0
        size = 250
        users: list[dict[str, Any]] = []
        seen: set[str] = set()
        reported_total = 0

        while True:
            data = await self.remnawave.get_all_users(
                start=start,
                size=size,
            )

            if isinstance(data, dict):
                value = data.get("total")
                if isinstance(value, int):
                    reported_total = value

            batch = self._extract_items(
                data,
                "users",
                "items",
                "data",
            )

            if not batch:
                break

            added = 0

            for remote in batch:
                identity = str(
                    remote.get("id")
                    or remote.get("shortUuid")
                    or remote.get("username")
                    or ""
                )

                if identity and identity in seen:
                    continue

                if identity:
                    seen.add(identity)

                users.append(remote)
                added += 1

            start += len(batch)

            if reported_total and start >= reported_total:
                break

            if len(batch) < size or added == 0:
                break

            if start > 100000:
                break

        return users, reported_total or len(users)

    async def _get_by_tg_id(
        self,
        tg_user_id: int,
    ) -> User | None:
        result = await self.session.execute(
            select(User).where(
                User.tg_user_id == tg_user_id
            )
        )
        return result.scalar_one_or_none()

    async def _get_by_remnawave_id(
        self,
        remnawave_user_id: str,
    ) -> User | None:
        result = await self.session.execute(
            select(User).where(
                User.remnawave_user_id
                == remnawave_user_id
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    def _remote_is_active(
        remote: dict[str, Any],
    ) -> bool:
        status = str(
            remote.get("status") or ""
        ).upper()

        return status in (
            "ACTIVE",
            "ENABLED",
        )

    async def sync_all(self) -> UserSyncResult:
        remote_users, remote_total = (
            await self._load_all_remote_users()
        )

        result = UserSyncResult(
            remnawave_total=remote_total,
        )

        for remote in remote_users:
            telegram_id = remote.get(
                "telegramId"
            )

            if telegram_id is None:
                result.without_telegram_id += 1
                continue

            try:
                telegram_id = int(
                    telegram_id
                )
            except (
                TypeError,
                ValueError,
            ):
                result.errors += 1
                continue

            result.with_telegram_id += 1

            remote_id_value = remote.get(
                "id"
            )

            if remote_id_value is None:
                result.errors += 1
                continue

            remote_id = str(
                remote_id_value
            )

            try:
                local = await self._get_by_tg_id(
                    telegram_id
                )

                # Защита от ситуации, когда один Remnawave ID уже
                # закреплён за другим локальным Telegram-пользователем.
                by_remote_id = (
                    await self._get_by_remnawave_id(
                        remote_id
                    )
                )

                if (
                    by_remote_id is not None
                    and (
                        local is None
                        or by_remote_id.id
                        != local.id
                    )
                ):
                    result.conflicts += 1
                    continue

                created = local is None

                if created:
                    local = User(
                        tg_user_id=telegram_id,
                        username=(
                            remote.get("username")
                            if isinstance(
                                remote.get("username"),
                                str,
                            )
                            else None
                        ),
                        full_name=(
                            remote.get("description")
                            if isinstance(
                                remote.get("description"),
                                str,
                            )
                            else None
                        ),
                    )
                    self.session.add(local)

                before = (
                    local.remnawave_user_id,
                    local.expires_at,
                    local.traffic_limit_bytes,
                    local.device_limit,
                    local.is_active,
                )

                local.remnawave_user_id = (
                    remote_id
                )

                local.expires_at = (
                    self._parse_datetime(
                        remote.get("expireAt")
                    )
                )

                traffic_limit = remote.get(
                    "trafficLimitBytes"
                )
                if isinstance(
                    traffic_limit,
                    (int, float),
                ):
                    local.traffic_limit_bytes = int(
                        traffic_limit
                    )

                device_limit = remote.get(
                    "hwidDeviceLimit"
                )
                if isinstance(
                    device_limit,
                    (int, float),
                ):
                    local.device_limit = int(
                        device_limit
                    )

                local.is_active = (
                    self._remote_is_active(
                        remote
                    )
                )

                after = (
                    local.remnawave_user_id,
                    local.expires_at,
                    local.traffic_limit_bytes,
                    local.device_limit,
                    local.is_active,
                )

                if created:
                    result.created += 1
                elif before != after:
                    result.updated += 1
                else:
                    result.unchanged += 1

                # Flush по каждой записи позволяет поймать конфликт
                # конкретного пользователя, не теряя весь импорт.
                await self.session.flush()

            except Exception:
                await self.session.rollback()
                result.errors += 1

        await self.session.commit()
        return result
