from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.config import settings


def main_user_menu(user_id: int | None = None) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(text="👤 Профиль", callback_data="user:profile")
    builder.button(text="📱 Устройства", callback_data="user:devices")
    builder.button(text="📊 Трафик", callback_data="user:traffic")
    builder.button(text="📦 Подписка", callback_data="user:get_subscription")

    if user_id is not None and user_id in settings.admin_ids:
        builder.button(text="🛠 Админка", callback_data="admin:menu")

    builder.adjust(1)
    return builder.as_markup()


def devices_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="⬅️ Назад", callback_data="user:menu")
    builder.adjust(1)
    return builder.as_markup()


def subscription_menu(url: str, user_id: int | None = None) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🔗 Перейти к подписке", url=url)
    builder.button(text="⬅️ Назад", callback_data="user:menu")

    if user_id is not None and user_id in settings.admin_ids:
        builder.button(text="🛠 Админка", callback_data="admin:menu")

    builder.adjust(1)
    return builder.as_markup()