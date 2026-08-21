from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db.models import User


def admin_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(text="📊 Мониторинг", callback_data="admin:monitoring")
    builder.button(text="👥 Пользователи", callback_data="admin:users")
    builder.button(text="📣 Рассылка", callback_data="admin:broadcast")
    builder.button(text="📜 Логи", callback_data="admin:logs")
    builder.button(text="⬅️ В главное меню", callback_data="user:menu")

    builder.adjust(1)
    return builder.as_markup()


def admin_monitoring_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(text="🔄 Обновить", callback_data="admin:monitoring")
    builder.button(
        text="👥 Синхронизировать пользователей",
        callback_data="admin:sync_users",
    )
    builder.button(text="⬅️ Админ-панель", callback_data="admin:menu")

    builder.adjust(1)
    return builder.as_markup()


def admin_users_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="📋 Список пользователей",
        callback_data="admin:users:list:1",
    )
    builder.button(
        text="🔎 Найти пользователя",
        callback_data="admin:find_user",
    )
    builder.button(text="⬅️ Админ-панель", callback_data="admin:menu")

    builder.adjust(1)
    return builder.as_markup()


def admin_users_page(
    users: list[User],
    *,
    page: int,
    pages: int,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    for user in users:
        username = user.username or f"TG {user.tg_user_id}"
        if len(username) > 32:
            username = username[:29] + "..."

        icon = "🟢" if user.is_active else "⛔"

        builder.button(
            text=f"{icon} {username}",
            callback_data=f"admin:user:{user.id}",
        )

    nav_buttons = 0

    if page > 1:
        builder.button(
            text="⬅️",
            callback_data=f"admin:users:list:{page - 1}",
        )
        nav_buttons += 1

    builder.button(
        text=f"{page}/{pages}",
        callback_data="admin:noop",
    )
    nav_buttons += 1

    if page < pages:
        builder.button(
            text="➡️",
            callback_data=f"admin:users:list:{page + 1}",
        )
        nav_buttons += 1

    # По одному пользователю на строку, затем отдельная строка навигации.
    if users:
        builder.adjust(*([1] * len(users)), nav_buttons)
    else:
        builder.adjust(nav_buttons)

    builder.row(
        *[
            button
            for button in []
        ]
    )

    builder.button(
        text="🔎 Поиск",
        callback_data="admin:find_user",
    )
    builder.button(
        text="⬅️ Пользователи",
        callback_data="admin:users",
    )
    builder.adjust(1)

    return builder.as_markup()


def admin_user_card_menu(
    *,
    user_id: int,
    status: str,
    subscription_url: str | None = None,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="⏳ +30 дней",
        callback_data=f"admin:user:extend:{user_id}:30",
    )
    builder.button(
        text="⏳ +60 дней",
        callback_data=f"admin:user:extend:{user_id}:60",
    )

    builder.button(
        text="📏 Лимит устройств",
        callback_data=f"admin:user:limit:{user_id}",
    )
    builder.button(
        text="📱 Устройства",
        callback_data=f"admin:user:devices:{user_id}",
    )

    if status == "DISABLED":
        builder.button(
            text="✅ Включить",
            callback_data=f"admin:user:enable:{user_id}",
        )
    else:
        builder.button(
            text="⛔ Отключить",
            callback_data=f"admin:user:disable:{user_id}",
        )

    if subscription_url:
        builder.button(
            text="🔗 Подписка",
            url=subscription_url,
        )

    builder.button(
        text="⬅️ К списку",
        callback_data="admin:users:list:1",
    )

    builder.adjust(2, 2, 1, 1, 1)
    return builder.as_markup()


def admin_user_limit_menu(
    user_id: int,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    for limit in (1, 2, 3, 4, 5, 10):
        builder.button(
            text=str(limit),
            callback_data=f"admin:user:setlimit:{user_id}:{limit}",
        )

    builder.button(
        text="⬅️ Назад",
        callback_data=f"admin:user:{user_id}",
    )

    builder.adjust(3, 3, 1)
    return builder.as_markup()


def admin_user_devices_menu(
    user_id: int,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="🔄 Обновить",
        callback_data=f"admin:user:devices:{user_id}",
    )
    builder.button(
        text="⬅️ Назад",
        callback_data=f"admin:user:{user_id}",
    )

    builder.adjust(1)
    return builder.as_markup()


def admin_back_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="⬅️ Админ-панель", callback_data="admin:menu")
    builder.adjust(1)
    return builder.as_markup()


def admin_broadcast_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="✏️ Создать рассылку",
        callback_data="admin:broadcast:new",
    )
    builder.button(
        text="📊 Последняя рассылка",
        callback_data="admin:broadcast:latest",
    )
    builder.button(
        text="⬅️ Админ-панель",
        callback_data="admin:menu",
    )

    builder.adjust(1)
    return builder.as_markup()


def admin_broadcast_confirm_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="🧪 Отправить тест себе",
        callback_data="admin:broadcast:test",
    )

    builder.button(
        text="✅ Отправить всем",
        callback_data="admin:broadcast:confirm",
    )

    builder.button(
        text="❌ Отмена",
        callback_data="admin:broadcast:cancel",
    )

    builder.adjust(1)

    return builder.as_markup()


def admin_broadcast_stats_menu(
    campaign_id: str,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="🔄 Обновить",
        callback_data=f"admin:broadcast:stats:{campaign_id}",
    )
    builder.button(
        text="⬅️ Рассылки",
        callback_data="admin:broadcast",
    )

    builder.adjust(1)
    return builder.as_markup()


def admin_logs_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="🤖 Bot",
        callback_data="admin:logs:bot",
    )
    builder.button(
        text="⚙️ Worker",
        callback_data="admin:logs:worker",
    )
    builder.button(
        text="❗ Ошибки bot",
        callback_data="admin:logs:bot:errors",
    )
    builder.button(
        text="❗ Ошибки worker",
        callback_data="admin:logs:worker:errors",
    )
    builder.button(
        text="🛠 Действия админов",
        callback_data="admin:logs:actions",
    )
    builder.button(
        text="📣 Ошибки рассылок",
        callback_data="admin:logs:broadcast",
    )
    builder.button(
        text="⬅️ Админ-панель",
        callback_data="admin:menu",
    )

    builder.adjust(2, 2, 1, 1, 1)
    return builder.as_markup()


def admin_log_view_menu(
    callback_data: str,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="🔄 Обновить",
        callback_data=callback_data,
    )
    builder.button(
        text="⬅️ Логи",
        callback_data="admin:logs",
    )

    builder.adjust(1)
    return builder.as_markup()


def admin_user_disable_confirm_menu(
    user_id: int,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text="⛔ Да, отключить",
        callback_data=f"admin:user:disable_confirm:{user_id}",
    )

    builder.button(
        text="⬅️ Отмена",
        callback_data=f"admin:user:{user_id}",
    )

    builder.adjust(1)

    return builder.as_markup()


def admin_user_extend_confirm_menu(
    user_id: int,
    days: int,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text=f"✅ Да, продлить на {days} дней",
        callback_data=f"admin:user:extend_confirm:{user_id}:{days}",
    )

    builder.button(
        text="⬅️ Отмена",
        callback_data=f"admin:user:{user_id}",
    )

    builder.adjust(1)

    return builder.as_markup()


def admin_user_limit_confirm_menu(
    user_id: int,
    limit: int,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    builder.button(
        text=f"✅ Установить лимит {limit}",
        callback_data=f"admin:user:setlimit_confirm:{user_id}:{limit}",
    )

    builder.button(
        text="⬅️ Отмена",
        callback_data=f"admin:user:{user_id}",
    )

    builder.adjust(1)

    return builder.as_markup()
