from __future__ import annotations

import uuid

from aiogram import F, Router
from aiogram.types import CallbackQuery

from app.bot.keyboards.user import (
    main_user_menu,
    order_menu,
    plans_menu,
)
from app.config import settings
from app.db.repositories import PlanRepo
from app.db.session import SessionLocal
from app.services.orders import OrderService
from app.services.payments import (
    InvalidOrderStatus,
    OrderNotFound,
    PaymentService,
)
from app.services.subscriptions_billing import (
    ProvisioningError,
    SubscriptionBillingService,
)


router = Router()


@router.callback_query(F.data == "buy:plans")
async def show_plans(callback: CallbackQuery) -> None:
    async with SessionLocal() as session:
        repo = PlanRepo(session)
        plans = await repo.list_active()

    if not plans:
        await callback.message.edit_text(
            "Сейчас нет доступных тарифов.",
            reply_markup=main_user_menu(callback.from_user.id),
        )
        await callback.answer()
        return

    await callback.message.edit_text(
        "💎 <b>Выберите подписку</b>\n\n"
        "Все тарифы включают доступ на 3 устройства.",
        reply_markup=plans_menu(plans),
    )

    await callback.answer()


@router.callback_query(F.data.startswith("buy:plan:"))
async def select_plan(callback: CallbackQuery) -> None:
    raw_plan_id = callback.data.removeprefix("buy:plan:")

    try:
        plan_id = uuid.UUID(raw_plan_id)
    except ValueError:
        await callback.answer(
            "Некорректный тариф.",
            show_alert=True,
        )
        return

    async with SessionLocal() as session:
        plans = PlanRepo(session)
        plan = await plans.get(plan_id)

        if plan is None or not plan.is_active:
            await callback.answer(
                "Этот тариф больше недоступен.",
                show_alert=True,
            )
            return

        service = OrderService(session)

        try:
            order = await service.create_order(
                tg_user_id=callback.from_user.id,
                plan_id=plan.id,
            )
        except ValueError as exc:
            await callback.answer(
                str(exc),
                show_alert=True,
            )
            return

    price_rub = order.amount / 100

    text = (
        "🧾 <b>Ваш заказ</b>\n\n"
        f"Срок: <b>{order.duration_days} дней</b>\n"
        f"Устройств: <b>{order.device_limit}</b>\n"
        f"Стоимость: <b>{price_rub:g} ₽</b>\n\n"
        "Номер заказа:\n"
        f"<code>{order.id}</code>\n\n"
        "После подключения платёжной системы "
        "здесь будет переход на страницу оплаты."
    )

    await callback.message.edit_text(
        text,
        reply_markup=order_menu(
            str(order.id),
            callback.from_user.id,
        ),
    )

    await callback.answer()


@router.callback_query(F.data.startswith("buy:test-paid:"))
async def confirm_test_payment(
    callback: CallbackQuery,
) -> None:
    if callback.from_user.id not in settings.admin_ids:
        await callback.answer(
            "Недостаточно прав.",
            show_alert=True,
        )
        return

    raw_order_id = callback.data.removeprefix(
        "buy:test-paid:"
    )

    try:
        order_id = uuid.UUID(raw_order_id)
    except ValueError:
        await callback.answer(
            "Некорректный ID заказа.",
            show_alert=True,
        )
        return

    async with SessionLocal() as session:
        payment_service = PaymentService(session)

        try:
            payment, created = (
                await payment_service.confirm_test_payment(
                    order_id=order_id,
                )
            )
        except OrderNotFound:
            await callback.answer(
                "Заказ не найден.",
                show_alert=True,
            )
            return
        except InvalidOrderStatus as exc:
            await callback.answer(
                str(exc),
                show_alert=True,
            )
            return

        provisioning = SubscriptionBillingService(
            session
        )

        try:
            subscription = (
                await provisioning.provision_order(
                    order_id=order_id,
                )
            )
        except ProvisioningError as exc:
            await callback.message.edit_text(
                "⚠️ <b>Оплата подтверждена, "
                "но активация пока не выполнена.</b>\n\n"
                f"Заказ: <code>{order_id}</code>\n\n"
                "Ошибка:\n"
                f"<code>{exc}</code>\n\n"
                "Заказ сохранён. Повторная обработка "
                "не начислит срок второй раз."
            )

            await callback.answer()
            return

    price_rub = payment.amount / 100

    expires = subscription.expires_at

    expires_text = (
        expires.strftime("%d.%m.%Y %H:%M UTC")
        if expires is not None
        else "—"
    )

    await callback.message.edit_text(
        "✅ <b>Подписка активирована</b>\n\n"
        f"Сумма: <b>{price_rub:g} ₽</b>\n"
        f"Устройств: <b>{subscription.device_limit}</b>\n"
        f"Действует до: <b>{expires_text}</b>\n\n"
        "Заказ:\n"
        f"<code>{order_id}</code>\n\n"
        "Статус заказа: <b>completed</b>"
    )

    await callback.answer(
        "Подписка активирована"
    )


@router.callback_query(F.data.startswith("buy:payment:"))
async def payment_stub(
    callback: CallbackQuery,
) -> None:
    await callback.answer(
        "Платёжная система пока не подключена.",
        show_alert=True,
    )
