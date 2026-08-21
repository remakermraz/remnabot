from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import Subscription
from app.db.repositories import (
    OrderRepo,
    SubscriptionRepo,
    UserRepo,
)
from app.services.remnawave import RemnawaveClient
from app.services.users import UserService


class ProvisioningError(Exception):
    pass


class OrderNotFound(ProvisioningError):
    pass


class OrderNotPaid(ProvisioningError):
    pass


class UserNotFound(ProvisioningError):
    pass


class RemoteUserError(ProvisioningError):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_datetime(
    value: datetime | str | None,
) -> datetime | None:
    if value is None:
        return None

    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )
        except ValueError:
            return None

    if value.tzinfo is None:
        value = value.replace(
            tzinfo=timezone.utc
        )

    return value.astimezone(
        timezone.utc
    )


def to_remnawave_iso(
    value: datetime,
) -> str:
    normalized = normalize_datetime(value)

    if normalized is None:
        raise ValueError("Invalid datetime")

    return normalized.isoformat().replace(
        "+00:00",
        "Z",
    )


def get_remote_expire_at(
    remote_user: dict[str, Any] | None,
) -> datetime | None:
    if not remote_user:
        return None

    for key in (
        "expireAt",
        "expiresAt",
        "expire_at",
    ):
        value = remote_user.get(key)

        if value is None:
            continue

        parsed = normalize_datetime(value)

        if parsed is not None:
            return parsed

    return None


class SubscriptionBillingService:
    def __init__(
        self,
        session: AsyncSession,
    ) -> None:
        self.session = session

        self.orders = OrderRepo(session)
        self.subscriptions = SubscriptionRepo(session)
        self.users = UserRepo(session)

        self.remnawave = RemnawaveClient()

    async def _close_implicit_transaction(self) -> None:
        """
        SQLAlchemy автоматически начинает транзакцию даже
        для SELECT.

        Перед началом явно управляемой транзакции закрываем
        возможную implicit transaction.
        """
        if self.session.in_transaction():
            await self.session.commit()

    async def _get_remote_user(
        self,
        *,
        remnawave_user_id: str | None,
        telegram_id: int,
    ) -> dict[str, Any] | None:
        remote_user = None

        if remnawave_user_id:
            try:
                remote_user = (
                    await self.remnawave.get_user_by_uuid(
                        remnawave_user_id
                    )
                )
            except Exception:
                remote_user = None

        if remote_user is None:
            try:
                remote_user = await self.remnawave.find_user(
                    telegram_id=telegram_id
                )
            except Exception:
                remote_user = None

        return remote_user

    async def provision_order(
        self,
        *,
        order_id: uuid.UUID,
    ) -> Subscription:
        """
        Активирует оплаченный заказ.

        Основные свойства:

        1. Один order_id может создать только одну Subscription.
        2. expires_at вычисляется один раз.
        3. Повторная обработка provisioning-заказа
           использует уже сохранённый expires_at.
        4. После успешного Remnawave PATCH заказ становится
           completed, а подписка active.
        """

        # ---------------------------------------------------------
        # ШАГ 1.
        # Получаем основные данные для определения текущего срока.
        # ---------------------------------------------------------

        await self._close_implicit_transaction()

        order = await self.orders.get(
            order_id
        )

        if order is None:
            await self._close_implicit_transaction()

            raise OrderNotFound(
                "Заказ не найден"
            )

        existing_subscription = (
            await self.subscriptions.get_by_order_id(
                order_id
            )
        )

        if (
            order.status == "completed"
            and existing_subscription is not None
        ):
            await self._close_implicit_transaction()

            return existing_subscription

        if order.status not in (
            "paid",
            "provisioning",
        ):
            await self._close_implicit_transaction()

            raise OrderNotPaid(
                f"Заказ имеет статус {order.status}"
            )

        user = await self.users.get_by_id(
            order.user_id
        )

        if user is None:
            await self._close_implicit_transaction()

            raise UserNotFound(
                "Пользователь заказа не найден"
            )

        # Сохраняем необходимые значения до commit.
        user_id = user.id
        telegram_id = user.tg_user_id
        username = user.username
        full_name = user.full_name
        remnawave_user_id = user.remnawave_user_id
        legacy_expires_at = normalize_datetime(
            user.expires_at
        )

        await self._close_implicit_transaction()

        # ---------------------------------------------------------
        # ШАГ 2.
        # Получаем актуальное состояние пользователя Remnawave.
        #
        # HTTP выполняется БЕЗ открытой SQL-транзакции.
        # ---------------------------------------------------------

        remote_user = await self._get_remote_user(
            remnawave_user_id=remnawave_user_id,
            telegram_id=telegram_id,
        )

        remote_expires_at = get_remote_expire_at(
            remote_user
        )

        # ---------------------------------------------------------
        # ШАГ 3.
        # Фиксируем целевой expires_at.
        #
        # Очень важно:
        # он вычисляется только при первом provisioning этого
        # конкретного order_id.
        # ---------------------------------------------------------

        await self._close_implicit_transaction()

        async with self.session.begin():
            order = await self.orders.get_for_update(
                order_id
            )

            if order is None:
                raise OrderNotFound(
                    "Заказ не найден"
                )

            subscription = (
                await self.subscriptions.get_by_order_id(
                    order.id
                )
            )

            # Другой процесс мог завершить заказ,
            # пока мы ходили в Remnawave.
            if (
                order.status == "completed"
                and subscription is not None
            ):
                return subscription

            if order.status not in (
                "paid",
                "provisioning",
            ):
                raise OrderNotPaid(
                    f"Заказ имеет статус {order.status}"
                )

            user = await self.users.get_by_id(
                order.user_id
            )

            if user is None:
                raise UserNotFound(
                    "Пользователь заказа не найден"
                )

            if subscription is None:
                now = utcnow()

                active_subscription = (
                    await self.subscriptions.get_active_for_user(
                        user.id
                    )
                )

                local_subscription_expire = None

                if active_subscription is not None:
                    local_subscription_expire = (
                        normalize_datetime(
                            active_subscription.expires_at
                        )
                    )

                # Выбираем самую позднюю действующую дату.
                #
                # Например:
                # сейчас            18.08
                # Remnawave         16.09
                # покупка          +30 дней
                #
                # новая дата       16.10
                candidates: list[datetime] = [
                    now
                ]

                for candidate in (
                    remote_expires_at,
                    legacy_expires_at,
                    local_subscription_expire,
                ):
                    if (
                        candidate is not None
                        and candidate > now
                    ):
                        candidates.append(
                            candidate
                        )

                base_date = max(
                    candidates
                )

                target_expire_at = (
                    base_date
                    + timedelta(
                        days=order.duration_days
                    )
                )

                subscription = Subscription(
                    user_id=user.id,
                    plan_id=order.plan_id,
                    order_id=order.id,

                    status="provisioning",

                    starts_at=base_date,
                    expires_at=target_expire_at,

                    device_limit=order.device_limit,
                    traffic_limit_bytes=(
                        order.traffic_limit_bytes
                    ),

                    auto_renew=False,
                )

                await self.subscriptions.add(
                    subscription
                )

            # Если subscription уже существует,
            # expires_at НЕ пересчитываем.
            #
            # Это и обеспечивает идемпотентность.
            order.status = "provisioning"

        # Здесь транзакция завершена COMMIT.

        # Сохраняем значения подписки в обычные Python-переменные,
        # чтобы не создавать дополнительные SELECT.
        subscription_id = subscription.id
        subscription_user_id = subscription.user_id
        target_expire_at = normalize_datetime(
            subscription.expires_at
        )
        device_limit = subscription.device_limit
        traffic_limit_bytes = (
            subscription.traffic_limit_bytes
        )

        if target_expire_at is None:
            raise ProvisioningError(
                "У подписки отсутствует expires_at"
            )

        expire_at_iso = to_remnawave_iso(
            target_expire_at
        )

        # ---------------------------------------------------------
        # ШАГ 4.
        # Получаем пользователя для provisioning.
        # ---------------------------------------------------------

        await self._close_implicit_transaction()

        user = await self.users.get_by_id(
            subscription_user_id
        )

        if user is None:
            await self._close_implicit_transaction()

            raise UserNotFound(
                "Пользователь не найден"
            )

        telegram_id = user.tg_user_id
        username = user.username
        full_name = user.full_name
        remnawave_user_id = user.remnawave_user_id

        await self._close_implicit_transaction()

        # ---------------------------------------------------------
        # ШАГ 5.
        # Получаем существующего Remnawave пользователя.
        # ---------------------------------------------------------

        remote_user = await self._get_remote_user(
            remnawave_user_id=remnawave_user_id,
            telegram_id=telegram_id,
        )

        # ---------------------------------------------------------
        # ШАГ 6.
        # Если пользователя действительно нет — создаём.
        # ---------------------------------------------------------

        if remote_user is None:
            try:
                remote_user = await self.remnawave.create_user(
                    username=(
                        UserService.build_remnawave_username(
                            tg_user_id=telegram_id,
                            username=username,
                        )
                    ),
                    status="ACTIVE",
                    traffic_limit_bytes=(
                        traffic_limit_bytes
                    ),
                    expire_at=expire_at_iso,
                    telegram_id=telegram_id,
                    description=full_name,
                    hwid_device_limit=device_limit,
                )

            except Exception as exc:
                raise RemoteUserError(
                    "Не удалось создать пользователя "
                    f"Remnawave: {exc}"
                ) from exc

        remote_uuid = (
            remote_user.get("uuid")
            or remote_user.get("id")
        )

        if not remote_uuid:
            raise RemoteUserError(
                "Remnawave не вернул UUID пользователя"
            )

        # ---------------------------------------------------------
        # ШАГ 7.
        # Одним PATCH выставляем итоговые параметры.
        #
        # Повторный запуск безопасен:
        # PATCH снова установит ТОТ ЖЕ expires_at.
        # ---------------------------------------------------------

        update_kwargs: dict[str, Any] = {
            "uuid": remote_uuid,
            "status": "ACTIVE",
            "expire_at": expire_at_iso,
            "telegram_id": telegram_id,
            "hwid_device_limit": device_limit,
        }

        if traffic_limit_bytes is not None:
            update_kwargs[
                "traffic_limit_bytes"
            ] = traffic_limit_bytes

        if settings.remnawave_internal_squad_uuid:
            update_kwargs[
                "active_internal_squads"
            ] = [
                settings.remnawave_internal_squad_uuid
            ]

        try:
            remote_user = (
                await self.remnawave.update_user(
                    **update_kwargs
                )
            )

        except Exception as exc:
            raise RemoteUserError(
                "Не удалось обновить пользователя "
                f"Remnawave: {exc}"
            ) from exc

        remote_uuid = (
            remote_user.get("uuid")
            or remote_user.get("id")
            or remote_uuid
        )

        remote_subscription_uuid = (
            remote_user.get("subscriptionUuid")
            or remote_user.get("subscriptionUUID")
        )

        # ---------------------------------------------------------
        # ШАГ 8.
        # Remnawave успешно обновлён.
        #
        # Фиксируем результат в PostgreSQL.
        # ---------------------------------------------------------

        await self._close_implicit_transaction()

        async with self.session.begin():
            order = await self.orders.get_for_update(
                order_id
            )

            if order is None:
                raise OrderNotFound(
                    "Заказ исчез во время provisioning"
                )

            subscription = (
                await self.subscriptions.get_by_order_id(
                    order_id
                )
            )

            if subscription is None:
                raise ProvisioningError(
                    "Локальная подписка исчезла"
                )

            # Если параллельный worker уже всё закончил,
            # ничего второй раз не делаем.
            if (
                order.status == "completed"
                and subscription.status == "active"
            ):
                return subscription

            subscription.status = "active"

            subscription.remnawave_user_id = (
                remote_uuid
            )

            if remote_subscription_uuid:
                subscription.subscription_uuid = (
                    remote_subscription_uuid
                )

            user = await self.users.get_by_id(
                subscription.user_id
            )

            if user is not None:
                user.remnawave_user_id = (
                    remote_uuid
                )

                if remote_subscription_uuid:
                    user.subscription_uuid = (
                        remote_subscription_uuid
                    )

                # Legacy-поля временно поддерживаем,
                # пока старые handlers ещё используют users.
                user.expires_at = (
                    subscription.expires_at
                )

                user.device_limit = (
                    subscription.device_limit
                )

                if (
                    subscription.traffic_limit_bytes
                    is not None
                ):
                    user.traffic_limit_bytes = (
                        subscription.traffic_limit_bytes
                    )

                user.is_active = True

            order.status = "completed"
            order.completed_at = utcnow()

        return subscription
