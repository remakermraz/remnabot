from __future__ import annotations

import hashlib
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Device
from app.db.repo import DeviceRepo, UserRepo
from app.services.remnawave import RemnawaveClient


class DeviceService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.user_repo = UserRepo(session)
        self.device_repo = DeviceRepo(session)
        self.remnawave = RemnawaveClient()

    @staticmethod
    def _parse_remote_datetime(
        value: str | None,
    ) -> datetime | None:
        if not value:
            return None

        try:
            normalized = value.replace("Z", "+00:00")
            dt = datetime.fromisoformat(normalized)
            return dt.replace(tzinfo=None)
        except Exception:
            return None

    @staticmethod
    def _extract_device_name(
        device_data: dict,
    ) -> str | None:
        for key in (
            "deviceName",
            "device_name",
            "name",
            "remark",
            "deviceModel",
            "device_model",
            "model",
            "userAgent",
            "user_agent",
        ):
            value = device_data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()

        nested = device_data.get("device")
        if isinstance(nested, dict):
            for key in (
                "name",
                "deviceName",
                "deviceModel",
                "model",
            ):
                value = nested.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()

        return None

    @staticmethod
    def _extract_platform(
        device_data: dict,
    ) -> str | None:
        for key in (
            "platform",
            "os",
            "userAgentPlatform",
            "deviceType",
            "deviceOs",
            "device_os",
            "verOs",
            "ver_os",
        ):
            value = device_data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()

        nested = device_data.get("device")
        if isinstance(nested, dict):
            for key in (
                "platform",
                "os",
                "deviceOs",
            ):
                value = nested.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()

        return None

    @staticmethod
    def _extract_os_version(
        device_data: dict,
    ) -> str | None:
        for key in (
            "osVersion",
            "os_version",
            "version",
            "verOs",
            "ver_os",
        ):
            value = device_data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()

        return None

    @staticmethod
    def _extract_last_seen(
        device_data: dict,
    ) -> datetime | None:
        for key in (
            "lastSeenAt",
            "last_seen_at",
            "updatedAt",
            "createdAt",
        ):
            value = device_data.get(key)
            if isinstance(value, str) and value.strip():
                parsed = DeviceService._parse_remote_datetime(value)
                if parsed is not None:
                    return parsed

        return None

    @staticmethod
    def _extract_used_bytes(
        device_data: dict,
    ) -> int | None:
        for key in (
            "usedBytes",
            "used_bytes",
            "totalBytes",
            "bytes",
        ):
            value = device_data.get(key)
            if isinstance(value, int):
                return value
            if isinstance(value, float):
                return int(value)

        return None

    @staticmethod
    def _device_token(
        hwid: str,
    ) -> str:
        """
        Короткий безопасный идентификатор для Telegram callback_data.

        Сам HWID в callback не передаётся, поэтому мы не упираемся
        в лимит Telegram 64 bytes и не доверяем произвольному HWID
        от клиента.
        """
        return hashlib.sha256(
            hwid.encode("utf-8")
        ).hexdigest()[:16]

    async def _get_local_device_by_hwid(
        self,
        *,
        user_id: int,
        hwid: str,
    ) -> Device | None:
        result = await self.session.execute(
            select(Device).where(
                Device.user_id == user_id,
                Device.hwid == hwid,
            )
        )
        return result.scalar_one_or_none()

    async def sync_user_devices(
        self,
        *,
        tg_user_id: int,
    ) -> list[Device]:
        local_user = await self.user_repo.get_by_tg_id(
            tg_user_id
        )

        if not local_user or not local_user.remnawave_user_id:
            raise ValueError(
                "Пользователь не найден"
            )

        remote_devices = await self.remnawave.list_user_devices(
            user_uuid=local_user.remnawave_user_id,
        )

        existing_devices = {
            device.hwid: device
            for device in await self.device_repo.list_by_user_id(
                local_user.id
            )
        }

        remote_hwids: set[str] = set()

        for item in remote_devices:
            hwid = item.get("hwid")

            if not isinstance(hwid, str) or not hwid.strip():
                continue

            hwid = hwid.strip()
            remote_hwids.add(hwid)

            device = existing_devices.get(hwid)

            if device is None:
                device = Device(
                    user_id=local_user.id,
                    hwid=hwid,
                )
                self.session.add(device)

            device.device_name = self._extract_device_name(item)
            device.platform = self._extract_platform(item)
            device.last_seen_at = self._extract_last_seen(item)

            extracted_used = self._extract_used_bytes(item)

            if extracted_used is not None and extracted_used > 0:
                device.used_bytes = extracted_used

        for hwid, device in existing_devices.items():
            if hwid not in remote_hwids:
                await self.session.delete(device)

        await self.session.commit()

        return await self.device_repo.list_by_user_id(
            local_user.id
        )

    async def list_local_devices(
        self,
        *,
        tg_user_id: int,
    ) -> list[Device]:
        local_user = await self.user_repo.get_by_tg_id(
            tg_user_id
        )

        if not local_user:
            return []

        return await self.device_repo.list_by_user_id(
            local_user.id
        )

    async def get_user_devices_with_stats(
        self,
        *,
        tg_user_id: int,
    ) -> list[dict]:
        """
        Оставлено для совместимости со старым кодом.

        Пользовательский UI больше не показывает трафик устройств,
        поэтому возвращаем обычный summary.
        """
        summary = await self.get_devices_summary(
            tg_user_id=tg_user_id
        )
        return summary["devices"]

    async def delete_device(
        self,
        *,
        tg_user_id: int,
        hwid: str,
    ) -> bool:
        local_user = await self.user_repo.get_by_tg_id(
            tg_user_id
        )

        if not local_user or not local_user.remnawave_user_id:
            raise ValueError(
                "Пользователь не найден"
            )

        # Обязательно проверяем принадлежность HWID текущему пользователю.
        remote_devices = await self.remnawave.list_user_devices(
            user_uuid=local_user.remnawave_user_id,
        )

        belongs_to_user = any(
            isinstance(item.get("hwid"), str)
            and item.get("hwid").strip() == hwid
            for item in remote_devices
        )

        if not belongs_to_user:
            raise ValueError(
                "Устройство не найдено или больше не принадлежит пользователю"
            )

        await self.remnawave.delete_hwid_device(
            hwid=hwid,
            user_uuid=local_user.remnawave_user_id,
        )

        local_device = await self._get_local_device_by_hwid(
            user_id=local_user.id,
            hwid=hwid,
        )

        if local_device:
            await self.session.delete(
                local_device
            )

        await self.session.commit()
        return True

    async def delete_all_devices(
        self,
        *,
        tg_user_id: int,
    ) -> bool:
        local_user = await self.user_repo.get_by_tg_id(
            tg_user_id
        )

        if not local_user or not local_user.remnawave_user_id:
            raise ValueError(
                "Пользователь не найден"
            )

        await self.remnawave.delete_all_user_hwid_devices(
            user_uuid=local_user.remnawave_user_id,
        )

        devices = await self.device_repo.list_by_user_id(
            local_user.id
        )

        for device in devices:
            await self.session.delete(
                device
            )

        await self.session.commit()
        return True

    async def get_devices_summary(
        self,
        *,
        tg_user_id: int,
    ) -> dict:
        local_user = await self.user_repo.get_by_tg_id(
            tg_user_id
        )

        if not local_user or not local_user.remnawave_user_id:
            raise ValueError(
                "Пользователь не найден"
            )

        remote_devices = await self.remnawave.list_user_devices(
            user_uuid=local_user.remnawave_user_id,
        )

        # Синхронизируем локальный кэш.
        synced_devices = await self.sync_user_devices(
            tg_user_id=tg_user_id
        )

        local_by_hwid = {
            device.hwid: device
            for device in synced_devices
        }

        devices: list[dict] = []

        for item in remote_devices:
            hwid = item.get("hwid")

            if not isinstance(hwid, str) or not hwid.strip():
                continue

            hwid = hwid.strip()
            local_device = local_by_hwid.get(hwid)

            devices.append(
                {
                    "token": self._device_token(hwid),
                    "hwid": hwid,
                    "device_name": (
                        self._extract_device_name(item)
                        or (
                            local_device.device_name
                            if local_device
                            else None
                        )
                    ),
                    "platform": (
                        self._extract_platform(item)
                        or (
                            local_device.platform
                            if local_device
                            else None
                        )
                    ),
                    "os_version": self._extract_os_version(item),
                    "last_seen_at": (
                        self._extract_last_seen(item)
                        or (
                            local_device.last_seen_at
                            if local_device
                            else None
                        )
                    ),
                }
            )

        return {
            "count": len(devices),
            "devices": devices,
        }

    async def get_device_by_token(
        self,
        *,
        tg_user_id: int,
        token: str,
    ) -> dict:
        summary = await self.get_devices_summary(
            tg_user_id=tg_user_id
        )

        for device in summary["devices"]:
            if device.get("token") == token:
                return device

        raise ValueError(
            "Устройство не найдено"
        )

    async def delete_device_by_token(
        self,
        *,
        tg_user_id: int,
        token: str,
    ) -> dict:
        device = await self.get_device_by_token(
            tg_user_id=tg_user_id,
            token=token,
        )

        await self.delete_device(
            tg_user_id=tg_user_id,
            hwid=device["hwid"],
        )

        return device
