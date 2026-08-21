from collections.abc import Iterable

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.config import settings
from app.db.models import Plan


def main_user_menu(
    user_id: int | None = None,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="💳 Купить подписку",
        callback_data="buy:plans",
    )
    builder.button(
        text="👤 Профиль",
        callback_data="user:profile",
    )
    builder.button(
        text="📦 Моя подписка",
        callback_data="user:get_subscription",
    )
    builder.button(
        text="📱 Мои устройства",
        callback_data="user:devices",
    )

    if (
        user_id is not None
        and user_id in settings.admin_ids
    ):
        builder.button(
            text="🛠 Админка",
            callback_data="admin:menu",
        )

    builder.adjust(1)
    return builder.as_markup()


def plans_menu(
    plans: Iterable[Plan],
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    for plan in plans:
        price_rub = plan.price / 100
        builder.button(
            text=f"💎 {plan.duration_days} дней — {price_rub:g} ₽",
            callback_data=f"buy:plan:{plan.id}",
        )

    builder.button(
        text="⬅️ Назад",
        callback_data="user:menu",
    )

    builder.adjust(1)
    return builder.as_markup()


def order_menu(
    order_id: str,
    user_id: int | None = None,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="💳 Перейти к оплате",
        callback_data=f"buy:payment:{order_id}",
    )

    if (
        user_id is not None
        and user_id in settings.admin_ids
    ):
        builder.button(
            text="🧪 ТЕСТ: подтвердить оплату",
            callback_data=f"buy:test-paid:{order_id}",
        )

    builder.button(
        text="⬅️ К тарифам",
        callback_data="buy:plans",
    )

    builder.adjust(1)
    return builder.as_markup()


def devices_menu(
    devices: list[dict] | None = None,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    for device in devices or []:
        token = device.get("token")
        if not token:
            continue

        name = device.get("device_name") or "Без названия"
        platform = device.get("platform")

        label = f"📱 {name}"
        if platform:
            label += f" · {platform}"

        builder.button(
            text=label[:60],
            callback_data=f"user:device:{token}",
        )

    builder.button(
        text="⬅️ Назад",
        callback_data="user:menu",
    )

    builder.adjust(1)
    return builder.as_markup()


def device_card_menu(
    token: str,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="🗑 Удалить устройство",
        callback_data=f"user:device-delete:{token}",
    )
    builder.button(
        text="⬅️ К устройствам",
        callback_data="user:devices",
    )

    builder.adjust(1)
    return builder.as_markup()


def device_delete_confirm_menu(
    token: str,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="🗑 Да, удалить",
        callback_data=f"user:device-delete-confirm:{token}",
    )
    builder.button(
        text="❌ Отмена",
        callback_data=f"user:device:{token}",
    )

    builder.adjust(1)
    return builder.as_markup()


def subscription_menu(
    *,
    status: str,
    url: str | None = None,
    user_id: int | None = None,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    normalized = (status or "UNKNOWN").upper()

    if normalized == "ACTIVE" and url:
        builder.button(
            text="🔗 Подключить устройство",
            url=url,
        )

    if normalized in (
        "ACTIVE",
        "EXPIRED",
        "DISABLED",
        "NOT_ACTIVATED",
    ):
        builder.button(
            text=(
                "💳 Купить подписку"
                if normalized == "NOT_ACTIVATED"
                else "💳 Продлить подписку"
            ),
            callback_data="buy:plans",
        )

    builder.button(
        text="⬅️ Назад",
        callback_data="user:menu",
    )

    if (
        user_id is not None
        and user_id in settings.admin_ids
    ):
        builder.button(
            text="🛠 Админка",
            callback_data="admin:menu",
        )

    builder.adjust(1)

    return builder.as_markup()
