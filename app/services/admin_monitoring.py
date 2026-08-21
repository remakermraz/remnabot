from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Device, Order, Subscription, User
from app.services.remnawave import RemnawaveClient


class AdminMonitoringService:
    """
    Сводка для Telegram-админки.

    PostgreSQL используется для локальной статистики бота/заказов.
    Remnawave используется как источник истины для VPN-пользователей,
    их статусов и HWID-устройств.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.remnawave = RemnawaveClient()

    @staticmethod
    def _parse_dt(value: Any) -> datetime | None:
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

    async def _count_model(self, model) -> int:
        value = await self.session.scalar(
            select(func.count()).select_from(model)
        )
        return int(value or 0)

    async def _order_counts(self) -> dict[str, int]:
        result = await self.session.execute(
            select(
                Order.status,
                func.count(Order.id),
            )
            .group_by(Order.status)
        )

        return {
            str(status): int(count)
            for status, count in result.all()
        }

    async def _local_subscription_counts(
        self,
    ) -> dict[str, int]:
        result = await self.session.execute(
            select(
                Subscription.status,
                func.count(Subscription.id),
            )
            .group_by(Subscription.status)
        )

        return {
            str(status): int(count)
            for status, count in result.all()
        }

    async def _load_all_remnawave_users(
        self,
    ) -> tuple[list[dict[str, Any]], int]:
        """
        Загружает всю текущую базу Remnawave через start/size.

        Не использует private _iter_all_users(), чтобы сервис мониторинга
        не зависел от внутренней реализации клиента.
        """
        start = 0
        size = 250
        result: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        reported_total = 0

        while True:
            data = await self.remnawave.get_all_users(
                start=start,
                size=size,
            )

            if isinstance(data, dict):
                total_value = data.get("total")
                if isinstance(total_value, int):
                    reported_total = total_value

            users = self._extract_items(
                data,
                "users",
                "items",
                "data",
            )

            if not users:
                break

            added = 0

            for user in users:
                identity = str(
                    user.get("id")
                    or user.get("shortUuid")
                    or user.get("username")
                    or ""
                )

                if identity and identity in seen_ids:
                    continue

                if identity:
                    seen_ids.add(identity)

                result.append(user)
                added += 1

            start += len(users)

            if reported_total and start >= reported_total:
                break

            if len(users) < size:
                break

            if added == 0:
                break

            if start > 100000:
                break

        return result, reported_total or len(result)

    async def _remnawave_stats(
        self,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        soon = now + timedelta(days=3)

        try:
            users, total = (
                await self._load_all_remnawave_users()
            )
        except Exception as exc:
            return {
                "available": False,
                "error": str(exc),
                "total_users": None,
                "with_telegram_id": None,
                "without_telegram_id": None,
                "linked_in_db": None,
                "not_imported": None,
                "active": None,
                "expired": None,
                "disabled": None,
                "expiring_3d": None,
                "devices": None,
            }

        status_counter: Counter[str] = Counter()
        expired = 0
        expiring_3d = 0

        for user in users:
            raw_status = str(
                user.get("status") or "UNKNOWN"
            ).upper()

            expires_at = self._parse_dt(
                user.get("expireAt")
            )

            if raw_status in (
                "DISABLED",
                "INACTIVE",
            ):
                status_counter["DISABLED"] += 1
                continue

            if (
                expires_at is not None
                and expires_at <= now
            ):
                expired += 1
                continue

            if raw_status in (
                "ACTIVE",
                "ENABLED",
            ):
                status_counter["ACTIVE"] += 1

                if (
                    expires_at is not None
                    and now < expires_at <= soon
                ):
                    expiring_3d += 1
            else:
                status_counter[raw_status] += 1

        devices_total: int | None = None

        try:
            device_data = (
                await self.remnawave.get_all_hwid_devices(
                    page=1,
                    size=1,
                )
            )

            if isinstance(device_data, dict):
                value = device_data.get("total")

                if isinstance(value, int):
                    devices_total = value
                else:
                    devices = self._extract_items(
                        device_data,
                        "devices",
                        "items",
                        "data",
                    )
                    devices_total = len(devices)
        except Exception:
            # Отказ HWID endpoint не должен скрывать всю админку.
            devices_total = None

        telegram_ids: set[int] = set()

        for user in users:
            value = user.get("telegramId")
            if value is None:
                continue
            try:
                telegram_ids.add(int(value))
            except (TypeError, ValueError):
                continue

        local_result = await self.session.execute(
            select(User.tg_user_id)
        )
        local_tg_ids = {
            int(value)
            for value in local_result.scalars().all()
        }

        linked_in_db = len(
            telegram_ids & local_tg_ids
        )

        return {
            "available": True,
            "error": None,
            "total_users": total,
            "with_telegram_id": len(telegram_ids),
            "without_telegram_id": max(
                0,
                total - len(telegram_ids),
            ),
            "linked_in_db": linked_in_db,
            "not_imported": max(
                0,
                len(telegram_ids) - linked_in_db,
            ),
            "active": status_counter.get(
                "ACTIVE",
                0,
            ),
            "expired": expired,
            "disabled": status_counter.get(
                "DISABLED",
                0,
            ),
            "expiring_3d": expiring_3d,
            "devices": devices_total,
        }

    async def get_summary(self) -> dict[str, Any]:
        local_users = await self._count_model(
            User
        )
        local_devices = await self._count_model(
            Device
        )
        local_subscriptions = (
            await self._count_model(
                Subscription
            )
        )
        order_counts = await self._order_counts()
        subscription_counts = (
            await self._local_subscription_counts()
        )
        remnawave = await self._remnawave_stats()

        return {
            "local_users": local_users,
            "local_devices": local_devices,
            "local_subscriptions": (
                local_subscriptions
            ),
            "order_counts": order_counts,
            "subscription_counts": (
                subscription_counts
            ),
            "remnawave": remnawave,
        }
