from __future__ import annotations

import html
from datetime import datetime

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.keyboards.admin import (
    admin_back_menu,
    admin_broadcast_confirm_menu,
    admin_broadcast_menu,
    admin_broadcast_stats_menu,
    admin_log_view_menu,
    admin_logs_menu,
    admin_menu,
    admin_monitoring_menu,
    admin_user_card_menu,
    admin_user_devices_menu,
    admin_user_disable_confirm_menu,
    admin_user_extend_confirm_menu,
    admin_user_limit_confirm_menu,
    admin_user_limit_menu,
    admin_users_menu,
    admin_users_page,
)
from app.bot.states.admin import AdminUserSearchState
from app.bot.states.broadcast import AdminBroadcastState
from app.config import settings
from app.db.session import SessionLocal
from app.services.admin_monitoring import AdminMonitoringService
from app.services.admin_logs import AdminLogsService
from app.services.admin_users import AdminUserService
from app.services.admin_broadcast import AdminBroadcastService
from app.services.remnawave_user_sync import RemnawaveUserSyncService


router = Router()


STATUS_TEXT = {
    "ACTIVE": "🟢 Активен",
    "EXPIRED": "🔴 Истёк",
    "DISABLED": "⛔ Отключён",
    "UNKNOWN": "⚪ Неизвестно",
}


def _is_admin(user_id: int) -> bool:
    return user_id in settings.admin_ids


def _fmt_dt(value: datetime | None) -> str:
    if value is None:
        return "—"

    return value.strftime("%d.%m.%Y %H:%M")


def _order_count(counts: dict[str, int], status: str) -> int:
    return int(counts.get(status, 0))


def _format_monitoring(summary: dict) -> str:
    remnawave = summary["remnawave"]
    orders = summary["order_counts"]

    if remnawave["available"]:
        remnawave_block = (
            "🌐 <b>Remnawave</b>\n"
            "API: <b>🟢 Доступен</b>\n"
            f"Пользователей: <b>{remnawave['total_users']}</b>\n"
            f"├ С Telegram ID: <b>{remnawave.get('with_telegram_id')}</b>\n"
            f"├ Без Telegram ID: <b>{remnawave.get('without_telegram_id')}</b>\n"
            f"├ Уже в БД: <b>{remnawave.get('linked_in_db')}</b>\n"
            f"└ Не импортировано: <b>{remnawave.get('not_imported')}</b>\n"
            f"🟢 Активных: <b>{remnawave['active']}</b>\n"
            f"🟡 Истекают ≤ 3 дней: <b>{remnawave['expiring_3d']}</b>\n"
            f"🔴 Истекли: <b>{remnawave['expired']}</b>\n"
            f"⛔ Отключены: <b>{remnawave['disabled']}</b>\n"
        )

        if remnawave.get("devices") is not None:
            remnawave_block += (
                f"📱 HWID-устройств: <b>{remnawave['devices']}</b>\n"
            )
    else:
        error_text = html.escape(
            str(remnawave.get("error") or "неизвестная ошибка")[:500]
        )

        remnawave_block = (
            "🌐 <b>Remnawave</b>\n"
            "API: <b>🔴 Недоступен</b>\n"
            f"Ошибка: <code>{error_text}</code>\n"
        )

    return (
        "📊 <b>Мониторинг</b>\n\n"
        "🤖 <b>Бот / PostgreSQL</b>\n"
        f"Пользователей в БД: <b>{summary['local_users']}</b>\n"
        f"Локальных устройств: <b>{summary['local_devices']}</b>\n"
        f"Записей подписок: <b>{summary['local_subscriptions']}</b>\n\n"
        f"{remnawave_block}\n"
        "💳 <b>Заказы</b>\n"
        f"Созданы: <b>{_order_count(orders, 'created')}</b>\n"
        f"Оплачены: <b>{_order_count(orders, 'paid')}</b>\n"
        f"Provisioning: <b>{_order_count(orders, 'provisioning')}</b>\n"
        f"Завершены: <b>{_order_count(orders, 'completed')}</b>\n"
        f"Отменены: <b>{_order_count(orders, 'cancelled')}</b>"
    )


def _format_user_card(card: dict) -> str:
    user = card["local"]
    remote = card["remote"]
    status = card["status"]

    remote_id = (
        remote.get("id")
        if remote
        else user.remnawave_user_id
    )

    username = html.escape(user.username or "—")
    full_name = html.escape(user.full_name or "—")

    return (
        "👤 <b>Пользователь</b>\n\n"
        f"Имя: <b>{full_name}</b>\n"
        f"Username: <code>@{username}</code>\n"
        f"Telegram ID: <code>{user.tg_user_id}</code>\n"
        f"Локальный ID: <code>{user.id}</code>\n"
        f"Remnawave ID: <code>{remote_id or '—'}</code>\n\n"
        f"Статус: <b>{STATUS_TEXT.get(status, status)}</b>\n"
        f"Действует до: <b>{_fmt_dt(card['expire_at'])}</b>\n"
        f"Устройств: <b>{card['device_count']} / "
        f"{card['device_limit'] if card['device_limit'] is not None else '—'}</b>\n"
        "Трафик: <b>Безлимитный</b>"
    )


async def _deny_message(message: Message) -> bool:
    if _is_admin(message.from_user.id):
        return False

    await message.answer("У вас нет доступа.")
    return True


async def _safe_edit_text(
    message,
    text: str,
    *,
    reply_markup=None,
) -> None:
    try:
        await message.edit_text(
            text,
            reply_markup=reply_markup,
        )
    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return
        raise


async def _deny_callback(callback: CallbackQuery) -> bool:
    if _is_admin(callback.from_user.id):
        return False

    await callback.answer("Нет доступа", show_alert=True)
    return True


async def _show_user_card(
    callback_or_message,
    *,
    user_id: int,
    edit: bool,
) -> None:
    async with SessionLocal() as session:
        service = AdminUserService(session)
        card = await service.get_card(user_id)

    if card is None:
        text = "Пользователь не найден."
        if edit:
            await callback_or_message.edit_text(
                text,
                reply_markup=admin_users_menu(),
            )
        else:
            await callback_or_message.answer(
                text,
                reply_markup=admin_users_menu(),
            )
        return

    markup = admin_user_card_menu(
        user_id=user_id,
        status=card["status"],
        subscription_url=card["subscription_url"],
    )

    text = _format_user_card(card)

    if edit:
        await callback_or_message.edit_text(
            text,
            reply_markup=markup,
        )
    else:
        await callback_or_message.answer(
            text,
            reply_markup=markup,
        )


@router.message(Command("admin"))
async def admin_cmd(message: Message, state: FSMContext) -> None:
    if await _deny_message(message):
        return

    await state.clear()

    await message.answer(
        "🛠 <b>Админ-панель</b>\n\nВыберите раздел:",
        reply_markup=admin_menu(),
    )


@router.callback_query(F.data == "admin:noop")
async def admin_noop(callback: CallbackQuery) -> None:
    if await _deny_callback(callback):
        return
    await callback.answer()


@router.callback_query(F.data == "admin:menu")
async def admin_menu_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if await _deny_callback(callback):
        return

    await state.clear()

    await _safe_edit_text(callback.message,
        "🛠 <b>Админ-панель</b>\n\nВыберите раздел:",
        reply_markup=admin_menu(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:monitoring")
async def admin_monitoring(callback: CallbackQuery) -> None:
    if await _deny_callback(callback):
        return

    await callback.answer("Обновляю...")

    async with SessionLocal() as session:
        summary = await AdminMonitoringService(session).get_summary()

    await _safe_edit_text(callback.message,
        _format_monitoring(summary),
        reply_markup=admin_monitoring_menu(),
    )


@router.callback_query(F.data == "admin:sync_users")
async def admin_sync_users(callback: CallbackQuery) -> None:
    if await _deny_callback(callback):
        return

    await callback.answer("Синхронизация запущена...")

    async with SessionLocal() as session:
        try:
            result = await RemnawaveUserSyncService(session).sync_all()
        except Exception as exc:
            await _safe_edit_text(callback.message,
                "❌ <b>Синхронизация не выполнена</b>\n\n"
                f"<code>{html.escape(str(exc)[:1000])}</code>",
                reply_markup=admin_monitoring_menu(),
            )
            return

    await _safe_edit_text(callback.message,
        "✅ <b>Синхронизация завершена</b>\n\n"
        f"Remnawave всего: <b>{result.remnawave_total}</b>\n"
        f"С Telegram ID: <b>{result.with_telegram_id}</b>\n"
        f"Без Telegram ID: <b>{result.without_telegram_id}</b>\n\n"
        f"Создано: <b>{result.created}</b>\n"
        f"Обновлено: <b>{result.updated}</b>\n"
        f"Без изменений: <b>{result.unchanged}</b>\n"
        f"Конфликтов: <b>{result.conflicts}</b>\n"
        f"Ошибок: <b>{result.errors}</b>",
        reply_markup=admin_monitoring_menu(),
    )


@router.callback_query(F.data == "admin:users")
async def admin_users(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if await _deny_callback(callback):
        return

    await state.clear()

    await _safe_edit_text(callback.message,
        "👥 <b>Пользователи</b>\n\n"
        "Можно открыть список либо найти пользователя "
        "по Telegram ID, username, локальному ID или Remnawave ID.",
        reply_markup=admin_users_menu(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:users:list:"))
async def admin_users_list(callback: CallbackQuery) -> None:
    if await _deny_callback(callback):
        return

    try:
        page = int(callback.data.rsplit(":", 1)[1])
    except (TypeError, ValueError):
        page = 1

    async with SessionLocal() as session:
        result = await AdminUserService(session).list_users(page=page)

    await _safe_edit_text(callback.message,
        "👥 <b>Пользователи</b>\n\n"
        f"Всего: <b>{result.total}</b>\n"
        "Нажмите на пользователя для управления.",
        reply_markup=admin_users_page(
            result.users,
            page=result.page,
            pages=result.pages,
        ),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:find_user")
async def admin_find_user(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if await _deny_callback(callback):
        return

    await state.set_state(
        AdminUserSearchState.waiting_for_user_identifier
    )

    await _safe_edit_text(
        callback.message,
        "🔎 <b>Поиск пользователя</b>\n\n"
        "Отправьте:\n"
        "• Telegram ID\n"
        "• @username\n"
        "• локальный ID\n"
        "• Remnawave ID",
        reply_markup=admin_users_menu(),
    )
    await callback.answer()


@router.message(AdminUserSearchState.waiting_for_user_identifier)
async def admin_search_user_message(
    message: Message,
    state: FSMContext,
) -> None:
    if await _deny_message(message):
        return

    identifier = (message.text or "").strip()

    async with SessionLocal() as session:
        user = await AdminUserService(session).find_user(identifier)

    await state.clear()

    if user is None:
        await message.answer(
            "❌ Пользователь не найден.",
            reply_markup=admin_users_menu(),
        )
        return

    await _show_user_card(
        message,
        user_id=user.id,
        edit=False,
    )


@router.callback_query(
    F.data.regexp(r"^admin:user:\d+$")
)
async def admin_user_card(callback: CallbackQuery) -> None:
    if await _deny_callback(callback):
        return

    user_id = int(callback.data.rsplit(":", 1)[1])

    await _show_user_card(
        callback.message,
        user_id=user_id,
        edit=True,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:user:disable:"))
async def admin_user_disable(callback: CallbackQuery) -> None:
    if await _deny_callback(callback):
        return

    user_id = int(callback.data.rsplit(":", 1)[1])

    async with SessionLocal() as session:
        card = await AdminUserService(session).get_card(user_id)

    if card is None:
        await callback.answer(
            "Пользователь не найден",
            show_alert=True,
        )
        return

    user = card["local"]

    username = html.escape(
        user.username or f"TG {user.tg_user_id}"
    )

    await _safe_edit_text(callback.message,
        "⚠️ <b>Подтверждение отключения</b>\n\n"
        f"Пользователь: <b>{username}</b>\n"
        f"Telegram ID: <code>{user.tg_user_id}</code>\n\n"
        "После отключения пользователь потеряет доступ "
        "к VPN.\n\n"
        "<b>Отключить пользователя?</b>",
        reply_markup=admin_user_disable_confirm_menu(user_id),
    )

    await callback.answer()


@router.callback_query(
    F.data.startswith("admin:user:disable_confirm:")
)
async def admin_user_disable_confirm(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    user_id = int(callback.data.rsplit(":", 1)[1])

    async with SessionLocal() as session:
        service = AdminUserService(session)

        try:
            await service.set_active(
                user_id=user_id,
                is_active=False,
                admin_tg_user_id=callback.from_user.id,
            )
        except Exception as exc:
            await callback.answer(
                f"Ошибка: {str(exc)[:150]}",
                show_alert=True,
            )
            return

    await _show_user_card(
        callback.message,
        user_id=user_id,
        edit=True,
    )

    await callback.answer("Пользователь отключён")


@router.callback_query(F.data.startswith("admin:user:enable:"))
async def admin_user_enable(callback: CallbackQuery) -> None:
    if await _deny_callback(callback):
        return

    user_id = int(callback.data.rsplit(":", 1)[1])

    async with SessionLocal() as session:
        service = AdminUserService(session)
        try:
            await service.set_active(
                user_id=user_id,
                is_active=True,
                admin_tg_user_id=callback.from_user.id,
            )
        except Exception as exc:
            await callback.answer(
                f"Ошибка: {str(exc)[:150]}",
                show_alert=True,
            )
            return

    await _show_user_card(
        callback.message,
        user_id=user_id,
        edit=True,
    )
    await callback.answer("Пользователь включён")


@router.callback_query(
    F.data.startswith("admin:user:extend:")
)
async def admin_user_extend(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    parts = callback.data.split(":")

    try:
        user_id = int(parts[3])
        days = int(parts[4])
    except (IndexError, ValueError):
        await callback.answer(
            "Некорректные данные",
            show_alert=True,
        )
        return

    if days not in (30, 60):
        await callback.answer(
            "Недопустимый срок продления",
            show_alert=True,
        )
        return

    async with SessionLocal() as session:
        card = await AdminUserService(session).get_card(user_id)

    if card is None:
        await callback.answer(
            "Пользователь не найден",
            show_alert=True,
        )
        return

    user = card["local"]

    username = html.escape(
        user.username or f"TG {user.tg_user_id}"
    )

    current_expires = _fmt_dt(
        card["expire_at"]
    )

    await _safe_edit_text(callback.message,
        "⚠️ <b>Подтверждение продления</b>\n\n"
        f"Пользователь: <b>{username}</b>\n"
        f"Telegram ID: <code>{user.tg_user_id}</code>\n"
        f"Текущий срок: <b>{current_expires}</b>\n\n"
        f"Продлить подписку на <b>{days} дней</b>?",
        reply_markup=admin_user_extend_confirm_menu(
            user_id,
            days,
        ),
    )

    await callback.answer()


@router.callback_query(
    F.data.startswith("admin:user:extend_confirm:")
)
async def admin_user_extend_confirm(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    parts = callback.data.split(":")

    try:
        user_id = int(parts[3])
        days = int(parts[4])
    except (IndexError, ValueError):
        await callback.answer(
            "Некорректные данные",
            show_alert=True,
        )
        return

    if days not in (30, 60):
        await callback.answer(
            "Недопустимый срок продления",
            show_alert=True,
        )
        return

    async with SessionLocal() as session:
        service = AdminUserService(session)

        try:
            expires = await service.extend(
                user_id=user_id,
                days=days,
                admin_tg_user_id=callback.from_user.id,
            )
        except Exception as exc:
            await callback.answer(
                f"Ошибка: {str(exc)[:150]}",
                show_alert=True,
            )
            return

    await _show_user_card(
        callback.message,
        user_id=user_id,
        edit=True,
    )

    await callback.answer(
        f"Продлено до {expires.strftime('%d.%m.%Y')}"
    )


@router.callback_query(F.data.startswith("admin:user:limit:"))
async def admin_user_limit(callback: CallbackQuery) -> None:
    if await _deny_callback(callback):
        return

    user_id = int(callback.data.rsplit(":", 1)[1])

    await _safe_edit_text(callback.message,
        "📏 <b>Лимит устройств</b>\n\n"
        "Выберите новый лимит:",
        reply_markup=admin_user_limit_menu(user_id),
    )
    await callback.answer()


@router.callback_query(
    F.data.startswith("admin:user:setlimit:")
)
async def admin_user_set_limit(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    parts = callback.data.split(":")

    try:
        user_id = int(parts[3])
        limit = int(parts[4])
    except (IndexError, ValueError):
        await callback.answer(
            "Некорректные данные",
            show_alert=True,
        )
        return

    if limit not in (1, 2, 3, 4, 5, 10):
        await callback.answer(
            "Недопустимый лимит",
            show_alert=True,
        )
        return

    async with SessionLocal() as session:
        card = await AdminUserService(session).get_card(user_id)

    if card is None:
        await callback.answer(
            "Пользователь не найден",
            show_alert=True,
        )
        return

    user = card["local"]

    username = html.escape(
        user.username or f"TG {user.tg_user_id}"
    )

    current_limit = (
        card["device_limit"]
        if card["device_limit"] is not None
        else "—"
    )

    await _safe_edit_text(callback.message,
        "⚠️ <b>Подтверждение лимита устройств</b>\n\n"
        f"Пользователь: <b>{username}</b>\n"
        f"Telegram ID: <code>{user.tg_user_id}</code>\n\n"
        f"Текущий лимит: <b>{current_limit}</b>\n"
        f"Новый лимит: <b>{limit}</b>\n\n"
        "<b>Применить новый лимит?</b>",
        reply_markup=admin_user_limit_confirm_menu(
            user_id,
            limit,
        ),
    )

    await callback.answer()


@router.callback_query(
    F.data.startswith("admin:user:setlimit_confirm:")
)
async def admin_user_set_limit_confirm(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    parts = callback.data.split(":")

    try:
        user_id = int(parts[3])
        limit = int(parts[4])
    except (IndexError, ValueError):
        await callback.answer(
            "Некорректные данные",
            show_alert=True,
        )
        return

    if limit not in (1, 2, 3, 4, 5, 10):
        await callback.answer(
            "Недопустимый лимит",
            show_alert=True,
        )
        return

    async with SessionLocal() as session:
        service = AdminUserService(session)

        try:
            await service.set_device_limit(
                user_id=user_id,
                limit=limit,
                admin_tg_user_id=callback.from_user.id,
            )
        except Exception as exc:
            await callback.answer(
                f"Ошибка: {str(exc)[:150]}",
                show_alert=True,
            )
            return

    await _show_user_card(
        callback.message,
        user_id=user_id,
        edit=True,
    )

    await callback.answer(
        f"Лимит установлен: {limit}"
    )


@router.callback_query(F.data.startswith("admin:user:devices:"))
async def admin_user_devices(callback: CallbackQuery) -> None:
    if await _deny_callback(callback):
        return

    user_id = int(callback.data.rsplit(":", 1)[1])

    async with SessionLocal() as session:
        card = await AdminUserService(session).get_card(user_id)

    if card is None:
        await callback.answer("Пользователь не найден", show_alert=True)
        return

    devices = card["devices"]

    if not devices:
        text = "📱 <b>Устройства</b>\n\nУстройств нет."
    else:
        lines = [
            "📱 <b>Устройства пользователя</b>\n",
            f"Всего: <b>{len(devices)}</b>\n",
        ]

        for index, device in enumerate(devices, 1):
            name = html.escape(
                str(
                    device.get("deviceName")
                    or device.get("device_name")
                    or device.get("name")
                    or "Без названия"
                )
            )
            platform = html.escape(
                str(
                    device.get("platform")
                    or device.get("os")
                    or "—"
                )
            )
            hwid = html.escape(str(device.get("hwid") or "—"))

            lines.append(
                f"{index}. <b>{name}</b>\n"
                f"   {platform}\n"
                f"   <code>{hwid}</code>"
            )

        text = "\n".join(lines)

    await _safe_edit_text(callback.message,
        text,
        reply_markup=admin_user_devices_menu(user_id),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:broadcast")
async def admin_broadcast(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if await _deny_callback(callback):
        return

    await state.clear()

    async with SessionLocal() as session:
        service = AdminBroadcastService(session)
        recipients = await service.recipient_count()

    await _safe_edit_text(callback.message,
        "📣 <b>Рассылки</b>\n\n"
        f"Получателей в базе: <b>{recipients}</b>\n\n"
        "Рассылка отправляется фоновым worker'ом, "
        "поэтому Telegram-бот не зависает во время отправки.",
        reply_markup=admin_broadcast_menu(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:broadcast:new")
async def admin_broadcast_new(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if await _deny_callback(callback):
        return

    await state.clear()
    await state.set_state(
        AdminBroadcastState.waiting_for_text
    )

    await _safe_edit_text(
        callback.message,
        "✏️ <b>Новая рассылка</b>\n\n"
        "Отправьте текст сообщения одним сообщением.\n\n"
        "Можно использовать HTML-разметку, например:\n"
        "<code>&lt;b&gt;Важное сообщение&lt;/b&gt;</code>\n\n"
        "Максимум: 4000 символов.",
        reply_markup=admin_broadcast_menu(),
    )
    await callback.answer()


@router.message(AdminBroadcastState.waiting_for_text)
async def admin_broadcast_text(
    message: Message,
    state: FSMContext,
) -> None:
    if await _deny_message(message):
        return

    text = message.text or ""

    if not text.strip():
        await message.answer(
            "❌ Нужен текст сообщения."
        )
        return

    if len(text) > 4000:
        await message.answer(
            "❌ Сообщение слишком длинное. "
            "Максимум 4000 символов."
        )
        return

    async with SessionLocal() as session:
        recipients = await AdminBroadcastService(
            session
        ).recipient_count()

    await state.update_data(
        broadcast_text=text
    )
    await state.set_state(
        AdminBroadcastState.waiting_for_confirmation
    )

    # Сам текст намеренно вставляем как есть:
    # администратор видит максимально близкий предпросмотр
    # того, что получат пользователи.
    await message.answer(
        "👁 <b>Предпросмотр рассылки</b>\n\n"
        f"{text}\n\n"
        "────────────\n"
        f"Получателей: <b>{recipients}</b>\n\n"
        "После подтверждения сообщения попадут в очередь.",
        reply_markup=admin_broadcast_confirm_menu(),
    )


@router.callback_query(F.data == "admin:broadcast:cancel")
async def admin_broadcast_cancel(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if await _deny_callback(callback):
        return

    await state.clear()

    await _safe_edit_text(callback.message,
        "📣 Рассылка отменена.",
        reply_markup=admin_broadcast_menu(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:broadcast:test")
async def admin_broadcast_test(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if await _deny_callback(callback):
        return

    current = await state.get_state()

    if current != AdminBroadcastState.waiting_for_confirmation.state:
        await callback.answer(
            "Черновик рассылки не найден.",
            show_alert=True,
        )
        return

    data = await state.get_data()

    text = str(
        data.get("broadcast_text") or ""
    )

    if not text.strip():
        await state.clear()

        await callback.answer(
            "Текст рассылки потерян. Создайте её заново.",
            show_alert=True,
        )
        return

    try:
        await callback.bot.send_message(
            chat_id=callback.from_user.id,
            text=text,
            parse_mode="HTML",
        )

    except TelegramBadRequest as exc:
        await callback.answer(
            "Telegram не принял сообщение. "
            f"Проверьте HTML: {str(exc)[:120]}",
            show_alert=True,
        )
        return

    except Exception as exc:
        await callback.answer(
            f"Ошибка тестовой отправки: {str(exc)[:120]}",
            show_alert=True,
        )
        return

    await callback.answer(
        "Тестовое сообщение отправлено вам"
    )


@router.callback_query(F.data == "admin:broadcast:confirm")
async def admin_broadcast_confirm(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if await _deny_callback(callback):
        return

    current = await state.get_state()

    if current != AdminBroadcastState.waiting_for_confirmation.state:
        await callback.answer(
            "Черновик рассылки не найден.",
            show_alert=True,
        )
        return

    data = await state.get_data()
    text = str(
        data.get("broadcast_text") or ""
    )

    if not text.strip():
        await state.clear()
        await callback.answer(
            "Текст рассылки потерян. Создайте её заново.",
            show_alert=True,
        )
        return

    async with SessionLocal() as session:
        service = AdminBroadcastService(session)

        try:
            campaign = await service.create_campaign(
                text=text,
                admin_tg_user_id=callback.from_user.id,
            )
        except ValueError as exc:
            await callback.answer(
                str(exc),
                show_alert=True,
            )
            return

    await state.clear()

    await _safe_edit_text(callback.message,
        "✅ <b>Рассылка поставлена в очередь</b>\n\n"
        f"Получателей: <b>{campaign.recipients}</b>\n"
        f"ID: <code>{campaign.campaign_id}</code>\n\n"
        "Worker начнёт отправку автоматически.",
        reply_markup=admin_broadcast_stats_menu(
            campaign.campaign_id
        ),
    )
    await callback.answer("Рассылка запущена")


async def _show_broadcast_stats(
    callback: CallbackQuery,
    campaign_id: str,
) -> None:
    async with SessionLocal() as session:
        service = AdminBroadcastService(session)
        stats = await service.get_campaign_stats(
            campaign_id
        )

    await _safe_edit_text(callback.message,
        "📊 <b>Статистика рассылки</b>\n\n"
        f"Всего: <b>{stats['total']}</b>\n"
        f"✅ Отправлено: <b>{stats['sent']}</b>\n"
        f"⏳ В очереди: <b>{stats['pending']}</b>\n"
        f"⚙️ Обрабатывается: <b>{stats['processing']}</b>\n"
        f"🚫 Заблокировали бота: <b>{stats['blocked']}</b>\n"
        f"❌ Ошибок: <b>{stats['failed']}</b>\n\n"
        f"ID: <code>{campaign_id}</code>",
        reply_markup=admin_broadcast_stats_menu(
            campaign_id
        ),
    )


@router.callback_query(F.data == "admin:broadcast:latest")
async def admin_broadcast_latest(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    async with SessionLocal() as session:
        service = AdminBroadcastService(session)
        campaign_id = await service.latest_campaign_id()

    if not campaign_id:
        await callback.answer(
            "Рассылок ещё не было.",
            show_alert=True,
        )
        return

    await _show_broadcast_stats(
        callback,
        campaign_id,
    )
    await callback.answer()


@router.callback_query(
    F.data.startswith("admin:broadcast:stats:")
)
async def admin_broadcast_stats(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    campaign_id = callback.data.removeprefix(
        "admin:broadcast:stats:"
    )

    await _show_broadcast_stats(
        callback,
        campaign_id,
    )
    await callback.answer()


@router.callback_query(F.data == "admin:logs")
async def admin_logs(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    await _safe_edit_text(callback.message,
        "📜 <b>Логи</b>\n\n"
        "Можно посмотреть последние записи приложений, "
        "ошибки и журнал административных действий.\n\n"
        "Чувствительные query-параметры и токены "
        "перед показом маскируются.",
        reply_markup=admin_logs_menu(),
    )
    await callback.answer()


async def _show_application_log(
    callback: CallbackQuery,
    *,
    component: str,
    errors_only: bool,
) -> None:
    async with SessionLocal() as session:
        service = AdminLogsService(
            session
        )
        text = service.application_log(
            component,
            lines=30,
            errors_only=errors_only,
        )

    title = (
        f"❗ Ошибки {component}"
        if errors_only
        else f"📜 {component}"
    )

    # Telegram message max is 4096 chars.
    escaped = html.escape(text)
    if len(escaped) > 3300:
        escaped = escaped[-3300:]

    suffix = (
        ":errors"
        if errors_only
        else ""
    )

    await _safe_edit_text(callback.message,
        f"{title}\n\n"
        f"<pre>{escaped}</pre>",
        reply_markup=admin_log_view_menu(
            f"admin:logs:{component}{suffix}"
        ),
    )


@router.callback_query(F.data == "admin:logs:bot")
async def admin_logs_bot(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    await _show_application_log(
        callback,
        component="bot",
        errors_only=False,
    )
    await callback.answer()


@router.callback_query(F.data == "admin:logs:worker")
async def admin_logs_worker(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    await _show_application_log(
        callback,
        component="worker",
        errors_only=False,
    )
    await callback.answer()


@router.callback_query(F.data == "admin:logs:bot:errors")
async def admin_logs_bot_errors(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    await _show_application_log(
        callback,
        component="bot",
        errors_only=True,
    )
    await callback.answer()


@router.callback_query(F.data == "admin:logs:worker:errors")
async def admin_logs_worker_errors(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    await _show_application_log(
        callback,
        component="worker",
        errors_only=True,
    )
    await callback.answer()


@router.callback_query(F.data == "admin:logs:actions")
async def admin_logs_actions(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    async with SessionLocal() as session:
        service = AdminLogsService(
            session
        )
        actions = await service.admin_actions(
            limit=20
        )

    if not actions:
        text = "Записей пока нет."
    else:
        lines = []

        for item in actions:
            created = (
                item.created_at.strftime(
                    "%d.%m %H:%M"
                )
                if item.created_at
                else "—"
            )

            details = html.escape(
                item.details or ""
            )

            if len(details) > 120:
                details = details[:117] + "..."

            lines.append(
                f"• <b>{created}</b> "
                f"<code>{html.escape(item.action)}</code>\n"
                f"  admin: <code>{item.admin_tg_user_id}</code>"
                + (
                    f" | user: <code>{item.target_user_id}</code>"
                    if item.target_user_id is not None
                    else ""
                )
                + (
                    f"\n  {details}"
                    if details
                    else ""
                )
            )

        text = "\n\n".join(lines)

    await _safe_edit_text(callback.message,
        "🛠 <b>Действия администраторов</b>\n\n"
        f"{text}",
        reply_markup=admin_log_view_menu(
            "admin:logs:actions"
        ),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:logs:broadcast")
async def admin_logs_broadcast(
    callback: CallbackQuery,
) -> None:
    if await _deny_callback(callback):
        return

    async with SessionLocal() as session:
        service = AdminLogsService(
            session
        )
        events = await service.broadcast_errors(
            limit=20
        )

    if not events:
        text = "Ошибок рассылок нет."
    else:
        lines = []

        for event in events:
            payload = event.payload or {}
            tg_id = payload.get(
                "tg_user_id",
                "—",
            )

            error = html.escape(
                (event.last_error or "—")[:180]
            )

            lines.append(
                f"• <b>{event.status}</b> "
                f"TG <code>{tg_id}</code>\n"
                f"  attempts: <b>{event.attempts}</b>\n"
                f"  <code>{error}</code>"
            )

        text = "\n\n".join(lines)

    await _safe_edit_text(callback.message,
        "📣 <b>Ошибки рассылок</b>\n\n"
        f"{text}",
        reply_markup=admin_log_view_menu(
            "admin:logs:broadcast"
        ),
    )
    await callback.answer()
