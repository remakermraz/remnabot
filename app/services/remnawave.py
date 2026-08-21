from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import parse_qsl, quote, urlsplit, urlunsplit

import httpx

from app.config import settings


class RemnawaveAPIError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        payload: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


@dataclass(slots=True)
class RemnawaveResult:
    ok: bool
    status_code: int
    data: dict[str, Any] | list[Any] | None
    raw_text: str | None = None


@dataclass(slots=True)
class RemnawaveAuthContext:
    api_base_url: str
    panel_auth_url: str | None = None
    protection_params: dict[str, str] | None = None


class RemnawaveClient:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        token: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = (base_url or settings.remnawave_base_url).strip()
        self.token = token or settings.remnawave_api_key
        self.timeout = timeout
        self._auth_context = self._build_auth_context(self.base_url)

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    @staticmethod
    def _strip_suffix(value: str, suffix: str) -> str:
        if value.endswith(suffix):
            return value[: -len(suffix)] or "/"
        return value

    async def get_internal_squad_by_uuid(self, squad_uuid: str) -> dict[str, Any] | None:
        candidates = (
            f"/api/internal-squads/{quote(squad_uuid, safe='')}",
            f"/api/internal-squads/by-uuid/{quote(squad_uuid, safe='')}",
        )

        for path in candidates:
            try:
                result = await self._request("GET", path)
                data = self._unwrap(result.data)

                if isinstance(data, dict) and isinstance(data.get("internalSquad"), dict):
                    return data["internalSquad"]
                if isinstance(data, dict):
                    return data
            except RemnawaveAPIError as exc:
                if exc.status_code == 404:
                    continue
                raise

        return None

    @staticmethod
    def _squad_has_user(squad_data: dict[str, Any] | None, user_uuid: str) -> bool:
        if not isinstance(squad_data, dict):
            return False

        for key in ("users", "members"):
            items = squad_data.get(key)
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict):
                        value = item.get("uuid") or item.get("id")
                        if str(value) == str(user_uuid):
                            return True
                    elif isinstance(item, str) and str(item) == str(user_uuid):
                        return True

        info = squad_data.get("info")
        if isinstance(info, dict):
            member_uuids = info.get("userUuids") or info.get("users")
            if isinstance(member_uuids, list):
                for item in member_uuids:
                    if isinstance(item, str) and str(item) == str(user_uuid):
                        return True

        return False

    async def assign_internal_squad(
        self,
        *,
        user_uuid: str,
        squad_uuid: str,
    ) -> bool:
        attempts: list[tuple[str, str, dict[str, Any]]] = [
            # варианты через сам squad
            (
                "PATCH",
                "/api/internal-squads",
                {
                    "uuid": squad_uuid,
                    "userUuids": [user_uuid],
                },
            ),
            (
                "PATCH",
                "/api/internal-squads",
                {
                    "uuid": squad_uuid,
                    "users": [user_uuid],
                },
            ),
            (
                "PATCH",
                "/api/internal-squads",
                {
                    "uuid": squad_uuid,
                    "addUsers": [user_uuid],
                },
            ),
            (
                "PATCH",
                f"/api/internal-squads/{quote(squad_uuid, safe='')}",
                {
                    "userUuids": [user_uuid],
                },
            ),
            (
                "PATCH",
                f"/api/internal-squads/{quote(squad_uuid, safe='')}",
                {
                    "users": [user_uuid],
                },
            ),
            (
                "PATCH",
                f"/api/internal-squads/{quote(squad_uuid, safe='')}",
                {
                    "addUsers": [user_uuid],
                },
            ),
            # старые попытки — на всякий случай
            (
                "POST",
                f"/api/internal-squads/{quote(squad_uuid, safe='')}/users",
                {"userUuids": [user_uuid]},
            ),
            (
                "POST",
                f"/api/internal-squads/{quote(squad_uuid, safe='')}/add-users",
                {"userUuids": [user_uuid]},
            ),
        ]

        for method, path, payload in attempts:
            try:
                await self._request(
                    method,
                    path,
                    json=payload,
                    expected_status=(200, 201, 204),
                )

                squad = await self.get_internal_squad_by_uuid(squad_uuid)
                if self._squad_has_user(squad, user_uuid):
                    return True
            except RemnawaveAPIError:
                continue
            except Exception:
                continue

        return False
          
    @classmethod
    def _build_auth_context(cls, raw_base_url: str) -> RemnawaveAuthContext:
        parsed = urlsplit(raw_base_url)
        if not parsed.scheme or not parsed.netloc:
            raise ValueError("REMNAWAVE_BASE_URL must be an absolute URL")

        path = parsed.path.rstrip("/") or "/"
        base_path = path
        panel_auth_url: str | None = None
        protection_params: dict[str, str] | None = None

        if path.endswith("/auth/login"):
            panel_auth_url = urlunsplit(parsed)
            protection_params = dict(parse_qsl(parsed.query, keep_blank_values=True)) or None
            base_path = cls._strip_suffix(path, "/auth/login")
        elif path.endswith("/api"):
            base_path = cls._strip_suffix(path, "/api")

        if base_path == "/":
            api_base_url = urlunsplit((parsed.scheme, parsed.netloc, "", "", "")).rstrip("/")
        else:
            api_base_url = urlunsplit((parsed.scheme, parsed.netloc, base_path.rstrip("/"), "", "")).rstrip("/")

        return RemnawaveAuthContext(
            api_base_url=api_base_url,
            panel_auth_url=panel_auth_url,
            protection_params=protection_params,
        )

    @property
    def api_base_url(self) -> str:
        return self._auth_context.api_base_url

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | list[Any] | None = None,
        expected_status: Iterable[int] = (200, 201),
    ) -> RemnawaveResult:
        url = f"{self.api_base_url}{path}"
        request_params: dict[str, Any] = {}
        if self._auth_context.protection_params:
            request_params.update(self._auth_context.protection_params)
        if params:
            request_params.update(params)

        async with httpx.AsyncClient(
            timeout=self.timeout,
            headers=self.headers,
            follow_redirects=True,
        ) as client:
            if self._auth_context.panel_auth_url:
                login_response = await client.get(self._auth_context.panel_auth_url)
                if login_response.status_code >= 400:
                    raise RemnawaveAPIError(
                        f"Panel auth bootstrap failed with status {login_response.status_code}",
                        status_code=login_response.status_code,
                        payload=login_response.text,
                    )

            response = await client.request(
                method=method,
                url=url,
                params=request_params or None,
                json=json,
            )

        content_type = response.headers.get("content-type", "")
        payload: dict[str, Any] | list[Any] | None = None
        raw_text: str | None = None

        if "application/json" in content_type:
            try:
                payload = response.json()
            except Exception:
                raw_text = response.text
        else:
            raw_text = response.text

        if response.status_code not in expected_status:
            detail = self._extract_error_detail(payload, raw_text)
            raise RemnawaveAPIError(
                f"Remnawave API error {response.status_code}: {detail}",
                status_code=response.status_code,
                payload=payload if payload is not None else raw_text,
            )

        return RemnawaveResult(
            ok=True,
            status_code=response.status_code,
            data=payload,
            raw_text=raw_text,
        )

    @staticmethod
    def _extract_error_detail(payload: Any, raw_text: str | None) -> str:
        if isinstance(payload, dict):
            for key in ("message", "error", "detail"):
                value = payload.get(key)
                if isinstance(value, str) and value.strip():
                    return value

            nested = payload.get("response")
            if isinstance(nested, dict):
                for key in ("message", "error", "detail"):
                    value = nested.get(key)
                    if isinstance(value, str) and value.strip():
                        return value

        if raw_text and raw_text.strip():
            return raw_text.strip()

        return "Unknown API error"

    @staticmethod
    def _unwrap(payload: dict[str, Any] | list[Any] | None) -> Any:
        if payload is None:
            return None
        if isinstance(payload, list):
            return payload
        if not isinstance(payload, dict):
            return payload
        if "response" in payload:
            return payload["response"]
        return payload

    @staticmethod
    def _pick_first_list(payload: Any, *keys: str) -> list[dict[str, Any]]:
        if isinstance(payload, dict):
            for key in keys:
                value = payload.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        return []

    async def ping(self) -> bool:
        try:
            await self.get_all_users(start=0, size=1)
            return True
        except Exception:
            return False

    # -------------------------------------------------------------------------
    # Users
    # -------------------------------------------------------------------------

    async def get_all_users(
        self,
        *,
        start: int | None = None,
        size: int | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if start is not None:
            params["start"] = start
        if size is not None:
            params["size"] = size

        result = await self._request(
            "GET",
            "/api/users",
            params=params or None,
        )
        data = self._unwrap(result.data)

        if isinstance(data, dict):
            return data

        users = self._pick_first_list(data, "users", "items", "data")
        return {"users": users, "total": len(users)}

    @staticmethod
    def _extract_users(data: Any) -> list[dict[str, Any]]:
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]

        if not isinstance(data, dict):
            return []

        for key in ("users", "items", "data"):
            value = data.get(key)

            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]

            if isinstance(value, dict):
                for nested_key in ("users", "items", "data"):
                    nested = value.get(nested_key)
                    if isinstance(nested, list):
                        return [item for item in nested if isinstance(item, dict)]

        return []

    async def _iter_all_users(
        self,
        *,
        batch_size: int = 250,
    ):
        start = 0
        seen_ids: set[str] = set()

        while True:
            data = await self.get_all_users(start=start, size=batch_size)
            users = self._extract_users(data)

            if not users:
                break

            new_users = 0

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

                new_users += 1
                yield user

            total = data.get("total") if isinstance(data, dict) else None
            start += len(users)

            if isinstance(total, int) and start >= total:
                break
            if len(users) < batch_size:
                break
            if new_users == 0:
                break
            if start > 100000:
                break

    @staticmethod
    def _coerce_user_id(value: str | int | None) -> int | None:
        if value is None:
            return None
        if isinstance(value, int):
            return value

        text = str(value).strip()
        if not text or not text.isdigit():
            return None

        return int(text)

    async def get_user_by_id(
        self,
        user_id: str | int,
    ) -> dict[str, Any] | None:
        numeric_id = self._coerce_user_id(user_id)
        if numeric_id is None:
            return None

        try:
            result = await self._request(
                "GET",
                f"/api/users/{numeric_id}",
            )
            data = self._unwrap(result.data)

            if isinstance(data, dict) and isinstance(data.get("user"), dict):
                return data["user"]
            if isinstance(data, dict):
                return data

        except RemnawaveAPIError as exc:
            if exc.status_code not in (400, 404):
                raise

        return None

    async def get_user_by_uuid(
        self,
        user_uuid: str | int,
    ) -> dict[str, Any] | None:
        # Legacy-compatible alias. Remnawave 3.x uses numeric user id.
        return await self.get_user_by_id(user_uuid)

    async def get_user_by_username(
        self,
        username: str,
    ) -> dict[str, Any] | None:
        try:
            result = await self._request(
                "GET",
                f"/api/users/by-username/{quote(username, safe='')}",
            )
            data = self._unwrap(result.data)

            if isinstance(data, dict) and isinstance(data.get("user"), dict):
                return data["user"]
            if isinstance(data, dict):
                return data

        except RemnawaveAPIError as exc:
            if exc.status_code != 404:
                raise

        username_cmp = username.casefold()

        async for item in self._iter_all_users():
            item_username = item.get("username")
            if (
                isinstance(item_username, str)
                and item_username.casefold() == username_cmp
            ):
                return item

        return None

    async def get_user_by_short_uuid(
        self,
        short_uuid: str,
    ) -> dict[str, Any] | None:
        try:
            result = await self._request(
                "GET",
                f"/api/users/by-short-uuid/{quote(short_uuid, safe='')}",
            )
            data = self._unwrap(result.data)

            if isinstance(data, dict) and isinstance(data.get("user"), dict):
                return data["user"]
            if isinstance(data, dict):
                return data

        except RemnawaveAPIError as exc:
            if exc.status_code != 404:
                raise

        async for item in self._iter_all_users():
            item_short_uuid = item.get("shortUuid") or item.get("shortUUID")
            if (
                item_short_uuid is not None
                and str(item_short_uuid) == str(short_uuid)
            ):
                return item

        return None

    async def find_user(
        self,
        *,
        uuid: str | int | None = None,
        username: str | None = None,
        short_uuid: str | None = None,
        telegram_id: int | None = None,
    ) -> dict[str, Any] | None:
        if uuid is not None:
            user = await self.get_user_by_id(uuid)
            if user is not None:
                return user

        if short_uuid:
            return await self.get_user_by_short_uuid(short_uuid)

        if telegram_id is not None:
            async for item in self._iter_all_users():
                value = item.get("telegramId")
                if value is not None and str(value) == str(telegram_id):
                    return item

        if username:
            return await self.get_user_by_username(username)

        return None

    async def create_user(
        self,
        *,
        username: str,
        status: str = "ACTIVE",
        traffic_limit_bytes: int | None = None,
        expire_at: str | None = None,
        telegram_id: int | None = None,
        description: str | None = None,
        hwid_device_limit: int | None = None,
        active_config_profile_uuid: str | None = None,
        inbound_uuid: str | None = None,
        raw_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "username": username,
            "status": status,
        }

        if traffic_limit_bytes is not None:
            payload["trafficLimitBytes"] = traffic_limit_bytes
        if expire_at is not None:
            payload["expireAt"] = expire_at
        if telegram_id is not None:
            payload["telegramId"] = telegram_id
        if description is not None:
            payload["description"] = description
        if hwid_device_limit is not None:
            payload["hwidDeviceLimit"] = hwid_device_limit
        if active_config_profile_uuid is not None:
            payload["activeConfigProfileUuid"] = active_config_profile_uuid
        if inbound_uuid is not None:
            payload["inboundUuid"] = inbound_uuid

        if raw_payload:
            payload.update(raw_payload)

        result = await self._request(
            "POST",
            "/api/users",
            json=payload,
            expected_status=(200, 201),
        )
        data = self._unwrap(result.data)

        if isinstance(data, dict) and isinstance(data.get("user"), dict):
            return data["user"]
        if isinstance(data, dict):
            return data

        raise RemnawaveAPIError(
            "Unexpected create_user response format",
            payload=data,
        )

    async def update_user(
        self,
        *,
        uuid: str | int,
        username: str | None = None,
        status: str | None = None,
        traffic_limit_bytes: int | None = None,
        expire_at: str | None = None,
        telegram_id: int | None = None,
        description: str | None = None,
        hwid_device_limit: int | None = None,
        active_config_profile_uuid: str | None = None,
        active_internal_squads: list[str] | None = None,
        raw_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        user_id = self._coerce_user_id(uuid)
        if user_id is None:
            raise RemnawaveAPIError(f"Invalid Remnawave user id: {uuid}")

        payload: dict[str, Any] = {"id": user_id}

        if username is not None:
            payload["username"] = username
        if status is not None:
            payload["status"] = status
        if traffic_limit_bytes is not None:
            payload["trafficLimitBytes"] = traffic_limit_bytes
        if expire_at is not None:
            payload["expireAt"] = expire_at
        if telegram_id is not None:
            payload["telegramId"] = telegram_id
        if description is not None:
            payload["description"] = description
        if hwid_device_limit is not None:
            payload["hwidDeviceLimit"] = hwid_device_limit
        if active_config_profile_uuid is not None:
            payload["activeConfigProfileUuid"] = active_config_profile_uuid
        if active_internal_squads is not None:
            payload["activeInternalSquads"] = active_internal_squads

        if raw_payload:
            payload.update(raw_payload)

        result = await self._request(
            "PATCH",
            "/api/users",
            json=payload,
        )
        data = self._unwrap(result.data)

        if isinstance(data, dict) and isinstance(data.get("user"), dict):
            return data["user"]
        if isinstance(data, dict):
            return data

        raise RemnawaveAPIError(
            "Unexpected update_user response format",
            payload=data,
        )

    async def delete_user(self, user_uuid: str | int) -> None:
        user_id = self._coerce_user_id(user_uuid)
        if user_id is None:
            raise RemnawaveAPIError(f"Invalid Remnawave user id: {user_uuid}")

        await self._request(
            "DELETE",
            f"/api/users/{user_id}",
            expected_status=(200, 204),
        )

    async def set_user_active(
        self,
        user_uuid: str | int,
        is_active: bool,
    ) -> dict[str, Any]:
        return await self.update_user(
            uuid=user_uuid,
            status="ACTIVE" if is_active else "DISABLED",
        )

    async def set_user_device_limit(
        self,
        user_uuid: str | int,
        limit: int,
    ) -> dict[str, Any]:
        return await self.update_user(
            uuid=user_uuid,
            hwid_device_limit=limit,
        )

    async def set_user_expire_at(
        self,
        user_uuid: str | int,
        expire_at_iso: str,
    ) -> dict[str, Any]:
        return await self.update_user(
            uuid=user_uuid,
            expire_at=expire_at_iso,
        )

    async def set_user_traffic_limit(
        self,
        user_uuid: str | int,
        traffic_limit_bytes: int,
    ) -> dict[str, Any]:
        return await self.update_user(
            uuid=user_uuid,
            traffic_limit_bytes=traffic_limit_bytes,
        )

    # -------------------------------------------------------------------------
    # Subscriptions
    # -------------------------------------------------------------------------

    async def get_subscription_info_by_short_uuid(
        self,
        short_uuid: str,
    ) -> dict[str, Any]:
        result = await self._request(
            "GET",
            f"/api/subscriptions/by-short-uuid/{quote(short_uuid, safe='')}",
        )
        data = self._unwrap(result.data)

        if isinstance(data, dict):
            return data

        raise RemnawaveAPIError(
            "Unexpected subscription response format",
            payload=data,
        )

    async def get_subscription_info_by_id(
        self,
        user_id: str | int,
    ) -> dict[str, Any]:
        numeric_id = self._coerce_user_id(user_id)
        if numeric_id is None:
            raise RemnawaveAPIError(f"Invalid Remnawave user id: {user_id}")

        result = await self._request(
            "GET",
            f"/api/subscriptions/by-id/{numeric_id}",
        )
        data = self._unwrap(result.data)

        if isinstance(data, dict):
            return data

        raise RemnawaveAPIError(
            "Unexpected subscription response format",
            payload=data,
        )

    async def get_subscription_info_by_uuid(
        self,
        subscription_uuid: str,
    ) -> dict[str, Any]:
        numeric_id = self._coerce_user_id(subscription_uuid)
        if numeric_id is None:
            raise RemnawaveAPIError(
                "Remnawave 3.x no longer supports subscription lookup by UUID"
            )

        return await self.get_subscription_info_by_id(numeric_id)

    async def get_subscription_url_for_user(
        self,
        user_uuid: str | int,
    ) -> str:
        user = await self.get_user_by_id(user_uuid)

        if not user:
            raise RemnawaveAPIError(f"User not found: {user_uuid}")

        for key in (
            "subscriptionUrl",
            "subscriptionURL",
            "subscription_url",
            "subUrl",
        ):
            value = user.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()

        short_uuid = user.get("shortUuid") or user.get("shortUUID")

        if isinstance(short_uuid, str) and short_uuid.strip():
            sub_data = await self.get_subscription_info_by_short_uuid(short_uuid)

            for key in (
                "subscriptionUrl",
                "url",
                "subscriptionURL",
                "subscription_url",
            ):
                value = sub_data.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()

        user_id = user.get("id")

        if user_id is not None:
            sub_data = await self.get_subscription_info_by_id(user_id)

            for key in (
                "subscriptionUrl",
                "url",
                "subscriptionURL",
                "subscription_url",
            ):
                value = sub_data.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()

        raise RemnawaveAPIError(
            "Could not determine subscription URL from user data",
            payload=user,
        )

    # -------------------------------------------------------------------------
    # Traffic
    # -------------------------------------------------------------------------

    async def get_user_bandwidth_stats_legacy(
        self,
        user_uuid: str | int,
    ) -> dict[str, Any]:
        user = await self.get_user_by_id(user_uuid)

        if not user:
            raise RemnawaveAPIError(f"User not found: {user_uuid}")

        traffic = user.get("userTraffic")
        return traffic if isinstance(traffic, dict) else {}

    async def get_user_total_traffic(
        self,
        user_uuid: str | int,
    ) -> dict[str, Any]:
        stats = await self.get_user_bandwidth_stats_legacy(user_uuid)

        total_used = (
            stats.get("usedTrafficBytes")
            or stats.get("lifetimeUsedTrafficBytes")
            or stats.get("totalBytes")
            or stats.get("usedBytes")
            or 0
        )

        return {
            "raw": stats,
            "total_used_bytes": total_used,
            "uplink_bytes": 0,
            "downlink_bytes": 0,
        }

    # -------------------------------------------------------------------------
    # HWID devices
    # -------------------------------------------------------------------------

    async def get_all_hwid_devices(
        self,
        *,
        page: int | None = None,
        size: int | None = None,
    ) -> dict[str, Any]:
        """
        Получает страницу HWID-устройств Remnawave.

        В текущей версии Remnawave фильтрация через userUuid может
        игнорироваться API, поэтому привязка к конкретному пользователю
        выполняется отдельно в list_user_devices() по числовому userId.
        """
        params: dict[str, Any] = {}

        if page is not None:
            params["page"] = page

        if size is not None:
            params["size"] = size

        result = await self._request(
            "GET",
            "/api/hwid/devices",
            params=params or None,
        )
        data = self._unwrap(result.data)

        if isinstance(data, dict):
            return data

        devices = self._pick_first_list(
            data,
            "devices",
            "items",
            "data",
        )

        return {
            "devices": devices,
            "total": len(devices),
        }

    @staticmethod
    def _extract_hwid_devices(
        data: Any,
    ) -> list[dict[str, Any]]:
        """
        Нормализует возможные форматы ответа HWID API.
        """
        if isinstance(data, list):
            return [
                item
                for item in data
                if isinstance(item, dict)
            ]

        if not isinstance(data, dict):
            return []

        for key in (
            "devices",
            "items",
            "data",
        ):
            value = data.get(key)

            if isinstance(value, list):
                return [
                    item
                    for item in value
                    if isinstance(item, dict)
                ]

            if isinstance(value, dict):
                for nested_key in (
                    "devices",
                    "items",
                    "data",
                ):
                    nested = value.get(nested_key)

                    if isinstance(nested, list):
                        return [
                            item
                            for item in nested
                            if isinstance(item, dict)
                        ]

        return []

    async def list_user_devices(
        self,
        *,
        user_uuid: str | None = None,
        username: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Возвращает HWID-устройства конкретного пользователя.

        HWID endpoint Remnawave возвращает у устройства числовое поле
        userId, а пользователь в остальной части API идентифицируется UUID.
        Поэтому сначала получаем пользователя и его внутренний числовой id,
        затем фильтруем устройства по device.userId.
        """
        if not user_uuid and not username:
            raise ValueError(
                "Необходимо передать user_uuid или username"
            )

        remote_user: dict[str, Any] | None = None

        if user_uuid:
            remote_user = await self.get_user_by_uuid(
                user_uuid
            )

        if remote_user is None and username:
            remote_user = await self.get_user_by_username(
                username
            )

        if remote_user is None:
            return []

        numeric_user_id = remote_user.get("id")

        if numeric_user_id is None:
            return []

        filtered: list[dict[str, Any]] = []
        seen_hwids: set[str] = set()

        page = 1
        size = 100

        # Защита на случай, если API игнорирует пагинацию и каждый раз
        # возвращает одну и ту же полную выборку.
        previous_page_signature: tuple[str, ...] | None = None

        while True:
            data = await self.get_all_hwid_devices(
                page=page,
                size=size,
            )

            devices = self._extract_hwid_devices(
                data
            )

            if not devices:
                break

            current_signature = tuple(
                str(item.get("hwid") or "")
                for item in devices[:10]
            )

            if (
                previous_page_signature is not None
                and current_signature == previous_page_signature
            ):
                break

            previous_page_signature = current_signature

            for item in devices:
                item_user_id = (
                    item.get("userId")
                    if item.get("userId") is not None
                    else item.get("user_id")
                )

                if str(item_user_id) != str(numeric_user_id):
                    continue

                hwid = item.get("hwid")

                if not isinstance(hwid, str):
                    continue

                hwid = hwid.strip()

                if not hwid or hwid in seen_hwids:
                    continue

                seen_hwids.add(hwid)
                filtered.append(item)

            total = data.get("total") if isinstance(data, dict) else None

            # Некоторые версии API возвращают всю выборку сразу, даже если
            # переданы page/size. В таком случае len(devices) может быть >= total.
            if isinstance(total, int) and total >= 0:
                if len(devices) >= total:
                    break

                if page * size >= total:
                    break

            # Если total отсутствует, короткая страница считается последней.
            if not isinstance(total, int) and len(devices) < size:
                break

            page += 1

            if page > 100:
                break

        return filtered

    async def get_user_devices_with_stats(
        self,
        *,
        user_uuid: str | None = None,
        username: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Совместимый метод для старого кода.

        Трафик устройств в пользовательском интерфейсе больше не используется,
        поэтому не выполняем отдельный stats-запрос для каждого HWID.
        """
        return await self.list_user_devices(
            user_uuid=user_uuid,
            username=username,
        )

    async def get_hwid_device_stats(
        self,
        hwid: str,
    ) -> dict[str, Any] | None:
        """
        Оставлено для административных функций.
        """
        candidates = (
            f"/api/hwid/devices/stats/{quote(hwid, safe='')}",
            f"/api/hwid/devices/{quote(hwid, safe='')}/stats",
        )

        for path in candidates:
            try:
                result = await self._request(
                    "GET",
                    path,
                )
                data = self._unwrap(result.data)

                if isinstance(data, dict):
                    return data

            except RemnawaveAPIError as exc:
                if exc.status_code == 404:
                    continue
                raise

        return None

    async def reset_hwid_device(
        self,
        hwid: str,
    ) -> dict[str, Any] | None:
        candidates = (
            f"/api/hwid/devices/reset/{quote(hwid, safe='')}",
            f"/api/hwid/devices/{quote(hwid, safe='')}/reset",
        )

        last_error: Exception | None = None

        for path in candidates:
            try:
                result = await self._request(
                    "POST",
                    path,
                    expected_status=(
                        200,
                        201,
                        204,
                    ),
                )

                if result.data is None:
                    return None

                data = self._unwrap(result.data)

                if isinstance(data, dict):
                    return data

                return None

            except Exception as exc:
                last_error = exc

        if last_error:
            raise last_error

        return None

    async def delete_hwid_device(
        self,
        *,
        hwid: str,
        user_uuid: str | int,
    ) -> None:
        if not hwid or not hwid.strip():
            raise ValueError("HWID не может быть пустым")

        user_id = self._coerce_user_id(user_uuid)

        if user_id is None:
            raise ValueError("Не удалось определить numeric userId")

        await self._request(
            "POST",
            "/api/hwid/devices/delete",
            json={
                "hwid": hwid.strip(),
                "userId": user_id,
            },
            expected_status=(200, 201, 204),
        )

    async def delete_all_user_hwid_devices(
        self,
        *,
        user_uuid: str | int | None = None,
        username: str | None = None,
    ) -> int:
        if user_uuid is None and not username:
            raise ValueError("Необходимо передать user id или username")

        remote_user: dict[str, Any] | None = None

        if user_uuid is not None:
            remote_user = await self.get_user_by_id(user_uuid)

        if remote_user is None and username:
            remote_user = await self.get_user_by_username(username)

        if remote_user is None:
            return 0

        remote_id = remote_user.get("id")

        if remote_id is None:
            raise ValueError("Не удалось определить userId пользователя Remnawave")

        devices = await self.list_user_devices(user_uuid=str(remote_id))
        deleted = 0

        for device in devices:
            hwid = device.get("hwid")

            if not isinstance(hwid, str) or not hwid.strip():
                continue

            await self.delete_hwid_device(
                hwid=hwid.strip(),
                user_uuid=str(remote_id),
            )
            deleted += 1

        return deleted

