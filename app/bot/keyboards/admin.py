from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def admin_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🔎 Найти пользователя", callback_data="admin:find_user")
    builder.button(text="⏳ Продлить подписку", callback_data="admin:extend_sub")
    builder.button(text="📏 Лимит устройств", callback_data="admin:set_device_limit")
    builder.button(text="👁 Данные пользователя", callback_data="admin:user_info")
    builder.button(text="🗑 Удалить пользователя", callback_data="admin:delete_user")
    builder.adjust(1)
    return builder.as_markup()