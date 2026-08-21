from __future__ import annotations

import asyncio
import logging
import signal
from datetime import datetime, timedelta, timezone

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from sqlalchemy import select

from app.config import settings
from app.logging import setup_logging
from app.db.models import Order, OutboxEvent
from app.db.session import SessionLocal
from app.services.subscriptions_billing import (
    ProvisioningError,
    SubscriptionBillingService,
)
from app.services.remnawave_user_sync import (
    RemnawaveUserSyncService,
)


CHECK_INTERVAL_SECONDS = 60
USER_SYNC_INTERVAL_SECONDS = 600
BROADCAST_INTERVAL_SECONDS = 2
BROADCAST_BATCH_SIZE = 20
BROADCAST_MAX_ATTEMPTS = 5
BATCH_SIZE = 20

logger = logging.getLogger("provisioning_worker")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def get_provisioning_order_ids() -> list:
    """
    Берёт небольшую пачку заказов, которые требуют повторного provisioning.

    Сам worker не меняет статус заказа вручную:
    финальный переход provisioning -> completed выполняет
    SubscriptionBillingService.provision_order().
    """
    async with SessionLocal() as session:
        result = await session.execute(
            select(Order.id)
            .where(Order.status == "provisioning")
            .order_by(Order.created_at.asc())
            .limit(BATCH_SIZE)
        )

        return list(result.scalars().all())


async def retry_order(order_id) -> bool:
    """
    Повторяет provisioning одного заказа.

    Возвращает True, если заказ успешно обработан.
    При временной/ожидаемой ошибке заказ остаётся provisioning
    и будет повторён на следующем цикле.
    """
    async with SessionLocal() as session:
        service = SubscriptionBillingService(session)

        try:
            subscription = await service.provision_order(
                order_id=order_id,
            )

        except ProvisioningError as exc:
            logger.warning(
                "Provisioning retry failed: order_id=%s error=%s",
                order_id,
                exc,
            )
            return False

        except Exception:
            logger.exception(
                "Unexpected provisioning retry error: order_id=%s",
                order_id,
            )
            return False

        logger.info(
            "Provisioning completed: order_id=%s subscription_id=%s expires_at=%s",
            order_id,
            getattr(subscription, "id", None),
            getattr(subscription, "expires_at", None),
        )
        return True


async def run_cycle() -> None:
    order_ids = await get_provisioning_order_ids()

    if not order_ids:
        logger.debug("No provisioning orders found")
        return

    logger.info(
        "Found %d provisioning order(s)",
        len(order_ids),
    )

    # Обрабатываем последовательно.
    # Это намеренно: при небольшой нагрузке так проще и безопаснее
    # для PostgreSQL и Remnawave API.
    for order_id in order_ids:
        await retry_order(order_id)


async def sync_remnawave_users() -> None:
    async with SessionLocal() as session:
        service = RemnawaveUserSyncService(
            session
        )

        result = await service.sync_all()

        logger.info(
            "Remnawave user sync completed: total=%s with_tg=%s without_tg=%s "
            "created=%s updated=%s unchanged=%s conflicts=%s errors=%s",
            result.remnawave_total,
            result.with_telegram_id,
            result.without_telegram_id,
            result.created,
            result.updated,
            result.unchanged,
            result.conflicts,
            result.errors,
        )


async def process_broadcast_batch() -> int:
    now = datetime.now(timezone.utc)

    async with SessionLocal() as session:
        result = await session.execute(
            select(OutboxEvent)
            .where(
                OutboxEvent.event_type == "admin_broadcast_message",
                OutboxEvent.status == "pending",
                (
                    OutboxEvent.next_attempt_at.is_(None)
                    | (OutboxEvent.next_attempt_at <= now)
                ),
            )
            .order_by(OutboxEvent.created_at)
            .with_for_update(skip_locked=True)
            .limit(BROADCAST_BATCH_SIZE)
        )

        events = list(result.scalars().all())

        if not events:
            await session.rollback()
            return 0

        for event in events:
            event.status = "processing"

        await session.commit()

    bot = Bot(token=settings.bot_token)

    processed = 0

    try:
        for event in events:
            payload = event.payload or {}
            tg_user_id = payload.get("tg_user_id")
            text = payload.get("text")

            if tg_user_id is None or not isinstance(text, str):
                async with SessionLocal() as session:
                    current = await session.get(
                        OutboxEvent,
                        event.id,
                    )
                    if current is not None:
                        current.status = "failed"
                        current.attempts += 1
                        current.last_error = "Invalid broadcast event payload"
                        current.processed_at = datetime.now(timezone.utc)
                        await session.commit()
                processed += 1
                continue

            try:
                await bot.send_message(
                    chat_id=int(tg_user_id),
                    text=text,
                    parse_mode=payload.get("parse_mode") or "HTML",
                )

            except TelegramForbiddenError as exc:
                async with SessionLocal() as session:
                    current = await session.get(OutboxEvent, event.id)
                    if current is not None:
                        current.status = "blocked"
                        current.attempts += 1
                        current.last_error = str(exc)[:1000]
                        current.processed_at = datetime.now(timezone.utc)
                        await session.commit()

            except TelegramRetryAfter as exc:
                async with SessionLocal() as session:
                    current = await session.get(OutboxEvent, event.id)
                    if current is not None:
                        current.status = "pending"
                        current.attempts += 1
                        current.last_error = str(exc)[:1000]
                        current.next_attempt_at = (
                            datetime.now(timezone.utc)
                            + timedelta(seconds=max(int(exc.retry_after), 1))
                        )
                        await session.commit()

            except (TelegramNetworkError, TelegramBadRequest) as exc:
                async with SessionLocal() as session:
                    current = await session.get(OutboxEvent, event.id)
                    if current is not None:
                        current.attempts += 1
                        current.last_error = str(exc)[:1000]

                        if current.attempts >= BROADCAST_MAX_ATTEMPTS:
                            current.status = "failed"
                            current.processed_at = datetime.now(timezone.utc)
                        else:
                            current.status = "pending"
                            current.next_attempt_at = (
                                datetime.now(timezone.utc)
                                + timedelta(seconds=30 * current.attempts)
                            )

                        await session.commit()

            except Exception as exc:
                async with SessionLocal() as session:
                    current = await session.get(OutboxEvent, event.id)
                    if current is not None:
                        current.attempts += 1
                        current.last_error = str(exc)[:1000]

                        if current.attempts >= BROADCAST_MAX_ATTEMPTS:
                            current.status = "failed"
                            current.processed_at = datetime.now(timezone.utc)
                        else:
                            current.status = "pending"
                            current.next_attempt_at = (
                                datetime.now(timezone.utc)
                                + timedelta(seconds=30 * current.attempts)
                            )

                        await session.commit()

            else:
                async with SessionLocal() as session:
                    current = await session.get(OutboxEvent, event.id)
                    if current is not None:
                        current.status = "sent"
                        current.attempts += 1
                        current.last_error = None
                        current.next_attempt_at = None
                        current.processed_at = datetime.now(timezone.utc)
                        await session.commit()

            processed += 1

            # ~20 msg/s: ниже Telegram global bot limit.
            await asyncio.sleep(0.05)

    finally:
        await bot.session.close()

    if processed:
        logger.info(
            "Broadcast batch processed: %s",
            processed,
        )

    return processed


async def worker_loop(stop_event: asyncio.Event) -> None:
    logger.info(
        "Worker started: provisioning=%ss user_sync=%ss broadcast=%ss",
        CHECK_INTERVAL_SECONDS,
        USER_SYNC_INTERVAL_SECONDS,
        BROADCAST_INTERVAL_SECONDS,
    )

    loop = asyncio.get_running_loop()
    last_provisioning = 0.0
    last_user_sync = 0.0
    last_broadcast = 0.0

    while not stop_event.is_set():
        now = loop.time()

        if (
            last_provisioning == 0.0
            or now - last_provisioning >= CHECK_INTERVAL_SECONDS
        ):
            try:
                await run_cycle()
            except Exception:
                logger.exception(
                    "Provisioning worker cycle failed"
                )
            finally:
                last_provisioning = now

        if (
            last_user_sync == 0.0
            or now - last_user_sync >= USER_SYNC_INTERVAL_SECONDS
        ):
            try:
                await sync_remnawave_users()
            except Exception:
                logger.exception(
                    "Remnawave user sync failed"
                )
            finally:
                last_user_sync = now

        if (
            last_broadcast == 0.0
            or now - last_broadcast >= BROADCAST_INTERVAL_SECONDS
        ):
            try:
                await process_broadcast_batch()
            except Exception:
                logger.exception(
                    "Broadcast worker cycle failed"
                )
            finally:
                last_broadcast = now

        try:
            await asyncio.wait_for(
                stop_event.wait(),
                timeout=1,
            )
        except asyncio.TimeoutError:
            pass

    logger.info("Worker stopped")


async def main() -> None:
    setup_logging(
        component="worker"
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    for sig in (
        signal.SIGTERM,
        signal.SIGINT,
    ):
        try:
            loop.add_signal_handler(
                sig,
                stop_event.set,
            )
        except NotImplementedError:
            pass

    await worker_loop(stop_event)


if __name__ == "__main__":
    asyncio.run(main())
