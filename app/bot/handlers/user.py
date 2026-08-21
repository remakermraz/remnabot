from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.bot.keyboards.user import (
    device_card_menu,
    device_delete_confirm_menu,
    devices_menu,
    main_user_menu,
    subscription_menu,
)
from app.db.session import SessionLocal
from app.services.devices import DeviceService
from app.services.subscriptions import SubscriptionService
from app.utils.dates import format_dt


router = Router()


STATUS_NAMES = {
    "ACTIVE": "🟢 Активна",
    "EXPIRED": "🔴 Истекла",
    "DISABLED": "⛔ Отключена",
    "NOT_ACTIVATED": "⚪ Не активирована",
    "LIMITED": "🟡 Ограничена",
    "UNKNOWN": "⚪ Неизвестно",
}


def format_status(
    status: str | None,
) -> str:
    normalized = (
        status or "UNKNOWN"
    ).upper()

    return STATUS_NAMES.get(
        normalized,
        f"⚪ {normalized}",
    )


def format_days_left(
    days: int | None,
) -> str:
    if days is None:
        return "—"

    if days <= 0:
        return "Истекла"

    if days == 1:
        return "1 день"

    if 2 <= days <= 4:
        return f"{days} дня"

    return f"{days} дней"


async def get_summary(
    *,
    tg_user_id: int,
    username: str | None,
    full_name: str | None,
) -> dict:
    async with SessionLocal() as session:
        service = SubscriptionService(
            session
        )

        return await service.get_subscription_summary_for_tg_user(
            tg_user_id=tg_user_id,
            username=username,
            full_name=full_name,
        )


def build_profile_text(
    summary: dict,
) -> str:
    status = format_status(
        summary.get("status")
    )

    expire_at = summary.get(
        "expire_at"
    )

    days_left = summary.get(
        "days_left"
    )

    device_limit = summary.get(
        "device_limit"
    )

    return (
        "👤 <b>Профиль</b>\n\n"
        f"Логин: <code>{summary.get('username') or '—'}</code>\n"
        f"Статус: <b>{status}</b>\n"
        f"Подписка до: <b>{format_dt(expire_at)}</b>\n"
        f"Осталось: <b>{format_days_left(days_left)}</b>\n"
        f"Устройств разрешено: <b>{device_limit if device_limit is not None else '—'}</b>\n"
        "Трафик: <b>Безлимитный</b>"
    )


def build_subscription_text(
    summary: dict,
) -> str:
    normalized = (
        summary.get("status") or "UNKNOWN"
    ).upper()
    status = format_status(normalized)
    expire_at = summary.get("expire_at")
    days_left = summary.get("days_left")
    device_limit = summary.get("device_limit")

    if normalized == "NOT_ACTIVATED":
        return (
            "📦 <b>Моя подписка</b>\n\n"
            f"Статус: <b>{status}</b>\n\n"
            "Подписка ещё не активирована.\n"
            "Выберите тариф, чтобы получить доступ к VPN."
        )

    if normalized == "EXPIRED":
        return (
            "📦 <b>Моя подписка</b>\n\n"
            f"Статус: <b>{status}</b>\n"
            f"Действовала до: <b>{format_dt(expire_at)}</b>\n"
            f"Устройств разрешено: <b>{device_limit if device_limit is not None else '—'}</b>\n"
            "Трафик: <b>Безлимитный</b>\n\n"
            "Чтобы снова пользоваться VPN, продлите подписку."
        )

    if normalized == "DISABLED":
        return (
            "📦 <b>Моя подписка</b>\n\n"
            f"Статус: <b>{status}</b>\n"
            f"Срок: <b>{format_dt(expire_at)}</b>\n"
            f"Устройств разрешено: <b>{device_limit if device_limit is not None else '—'}</b>\n"
            "Трафик: <b>Безлимитный</b>\n\n"
            "Доступ к подписке отключён."
        )

    text = (
        "📦 <b>Моя подписка</b>\n\n"
        f"Статус: <b>{status}</b>\n"
        f"Действует до: <b>{format_dt(expire_at)}</b>\n"
        f"Осталось: <b>{format_days_left(days_left)}</b>\n"
        f"Устройств разрешено: <b>{device_limit if device_limit is not None else '—'}</b>\n"
        "Трафик: <b>Безлимитный</b>"
    )

    if normalized == "ACTIVE":
        text += "\n\nНажмите кнопку ниже для подключения устройства."

    return text

def build_devices_text(
    summary: dict,
    *,
    device_limit: int | None = None,
) -> str:
    count = summary["count"]

    if device_limit is not None:
        count_text = f"{count} / {device_limit}"
    else:
        count_text = str(count)

    if not summary["devices"]:
        return (
            "📱 <b>Мои устройства</b>\n\n"
            f"Подключено: <b>{count_text}</b>\n\n"
            "У вас пока нет зарегистрированных устройств."
        )

    parts = [
        "📱 <b>Мои устройства</b>\n",
        f"Подключено: <b>{count_text}</b>\n",
    ]

    for index, device in enumerate(
        summary["devices"],
        start=1,
    ):
        parts.append(
            f"{index}. <b>{device.get('device_name') or 'Без названия'}</b>\n"
            f"   Платформа: {device.get('platform') or '—'}\n"
            f"   Последняя активность: "
            f"{format_dt(device.get('last_seen_at'))}\n"
        )

    parts.append(
        "\nВыберите устройство ниже, чтобы открыть его."
    )

    return "\n".join(parts)


def build_device_card_text(
    device: dict,
) -> str:
    platform = device.get("platform") or "—"
    os_version = device.get("os_version")

    if os_version:
        platform = f"{platform} {os_version}"

    return (
        "📱 <b>Устройство</b>\n\n"
        f"Название: <b>{device.get('device_name') or 'Без названия'}</b>\n"
        f"Платформа: <b>{platform}</b>\n"
        f"Последняя активность: "
        f"<b>{format_dt(device.get('last_seen_at'))}</b>\n"
        f"HWID: <code>{device.get('hwid') or '—'}</code>"
    )


async def load_devices(
    tg_user_id: int,
) -> dict:
    async with SessionLocal() as session:
        service = DeviceService(
            session
        )
        return await service.get_devices_summary(
            tg_user_id=tg_user_id
        )


async def load_device(
    *,
    tg_user_id: int,
    token: str,
) -> dict:
    async with SessionLocal() as session:
        service = DeviceService(
            session
        )
        return await service.get_device_by_token(
            tg_user_id=tg_user_id,
            token=token,
        )


@router.message(Command("profile"))
async def profile_cmd(
    message: Message,
) -> None:
    try:
        summary = await get_summary(
            tg_user_id=message.from_user.id,
            username=message.from_user.username,
            full_name=message.from_user.full_name,
        )

    except ValueError as exc:
        await message.answer(
            f"⚠️ {exc}",
            reply_markup=main_user_menu(
                message.from_user.id
            ),
        )
        return

    await message.answer(
        build_profile_text(summary),
        reply_markup=main_user_menu(
            message.from_user.id
        ),
    )


@router.message(Command("devices"))
async def devices_cmd(
    message: Message,
) -> None:
    try:
        devices_summary = await load_devices(
            message.from_user.id
        )

        subscription_summary = await get_summary(
            tg_user_id=message.from_user.id,
            username=message.from_user.username,
            full_name=message.from_user.full_name,
        )

    except ValueError as exc:
        await message.answer(
            f"⚠️ {exc}",
            reply_markup=main_user_menu(
                message.from_user.id
            ),
        )
        return

    await message.answer(
        build_devices_text(
            devices_summary,
            device_limit=subscription_summary.get(
                "device_limit"
            ),
        ),
        reply_markup=devices_menu(
            devices_summary["devices"]
        ),
    )


@router.callback_query(
    F.data == "user:menu"
)
async def user_menu_callback(
    callback: CallbackQuery,
) -> None:
    await callback.message.edit_text(
        "Главное меню:",
        reply_markup=main_user_menu(
            callback.from_user.id
        ),
    )

    await callback.answer()


@router.callback_query(
    F.data == "user:profile"
)
async def profile_callback(
    callback: CallbackQuery,
) -> None:
    try:
        summary = await get_summary(
            tg_user_id=callback.from_user.id,
            username=callback.from_user.username,
            full_name=callback.from_user.full_name,
        )

    except ValueError as exc:
        await callback.message.edit_text(
            f"⚠️ {exc}",
            reply_markup=main_user_menu(
                callback.from_user.id
            ),
        )

        await callback.answer()
        return

    await callback.message.edit_text(
        build_profile_text(summary),
        reply_markup=main_user_menu(
            callback.from_user.id
        ),
    )

    await callback.answer()


@router.callback_query(
    F.data == "user:get_subscription"
)
async def get_subscription_callback(
    callback: CallbackQuery,
) -> None:
    async with SessionLocal() as session:
        service = SubscriptionService(
            session
        )

        try:
            summary = (
                await service.get_subscription_summary_for_tg_user(
                    tg_user_id=callback.from_user.id,
                    username=callback.from_user.username,
                    full_name=callback.from_user.full_name,
                )
            )

            status = (
                summary.get("status") or "UNKNOWN"
            ).upper()

            url = None

            # Ссылку подключения выдаём только для реально активной подписки.
            if status == "ACTIVE":
                url = (
                    await service.get_subscription_url_for_tg_user(
                        tg_user_id=callback.from_user.id,
                        username=callback.from_user.username,
                        full_name=callback.from_user.full_name,
                    )
                )

        except ValueError as exc:
            await callback.message.edit_text(
                f"⚠️ {exc}",
                reply_markup=main_user_menu(
                    callback.from_user.id
                ),
            )

            await callback.answer()
            return

    await callback.message.edit_text(
        build_subscription_text(
            summary
        ),
        reply_markup=subscription_menu(
            status=status,
            url=url,
            user_id=callback.from_user.id,
        ),
    )

    await callback.answer()


@router.callback_query(
    F.data == "user:devices"
)
async def devices_callback(
    callback: CallbackQuery,
) -> None:
    try:
        devices_summary = await load_devices(
            callback.from_user.id
        )

        subscription_summary = await get_summary(
            tg_user_id=callback.from_user.id,
            username=callback.from_user.username,
            full_name=callback.from_user.full_name,
        )

    except ValueError as exc:
        await callback.message.edit_text(
            f"⚠️ {exc}",
            reply_markup=main_user_menu(
                callback.from_user.id
            ),
        )

        await callback.answer()
        return

    await callback.message.edit_text(
        build_devices_text(
            devices_summary,
            device_limit=subscription_summary.get(
                "device_limit"
            ),
        ),
        reply_markup=devices_menu(
            devices_summary["devices"]
        ),
    )

    await callback.answer()


@router.callback_query(
    F.data.startswith("user:device:")
)
async def device_card_callback(
    callback: CallbackQuery,
) -> None:
    token = callback.data.removeprefix(
        "user:device:"
    )

    try:
        device = await load_device(
            tg_user_id=callback.from_user.id,
            token=token,
        )

    except ValueError as exc:
        await callback.answer(
            str(exc),
            show_alert=True,
        )
        return

    await callback.message.edit_text(
        build_device_card_text(
            device
        ),
        reply_markup=device_card_menu(
            token
        ),
    )

    await callback.answer()


@router.callback_query(
    F.data.startswith("user:device-delete:")
)
async def device_delete_callback(
    callback: CallbackQuery,
) -> None:
    token = callback.data.removeprefix(
        "user:device-delete:"
    )

    try:
        device = await load_device(
            tg_user_id=callback.from_user.id,
            token=token,
        )

    except ValueError as exc:
        await callback.answer(
            str(exc),
            show_alert=True,
        )
        return

    await callback.message.edit_text(
        "⚠️ <b>Удалить устройство?</b>\n\n"
        f"<b>{device.get('device_name') or 'Без названия'}</b>\n"
        f"{device.get('platform') or '—'}\n\n"
        "После удаления для повторного подключения "
        "устройство потребуется зарегистрировать заново.",
        reply_markup=device_delete_confirm_menu(
            token
        ),
    )

    await callback.answer()


@router.callback_query(
    F.data.startswith("user:device-delete-confirm:")
)
async def device_delete_confirm_callback(
    callback: CallbackQuery,
) -> None:
    token = callback.data.removeprefix(
        "user:device-delete-confirm:"
    )

    async with SessionLocal() as session:
        service = DeviceService(
            session
        )

        try:
            device = await service.delete_device_by_token(
                tg_user_id=callback.from_user.id,
                token=token,
            )

        except ValueError as exc:
            await callback.answer(
                str(exc),
                show_alert=True,
            )
            return

        except Exception:
            await callback.answer(
                "Не удалось удалить устройство. Попробуйте позже.",
                show_alert=True,
            )
            return

    try:
        devices_summary = await load_devices(
            callback.from_user.id
        )

        subscription_summary = await get_summary(
            tg_user_id=callback.from_user.id,
            username=callback.from_user.username,
            full_name=callback.from_user.full_name,
        )

        await callback.message.edit_text(
            "✅ <b>Устройство удалено</b>\n\n"
            f"{device.get('device_name') or 'Без названия'}\n\n"
            + build_devices_text(
                devices_summary,
                device_limit=subscription_summary.get(
                    "device_limit"
                ),
            ),
            reply_markup=devices_menu(
                devices_summary["devices"]
            ),
        )

    except ValueError:
        await callback.message.edit_text(
            "✅ <b>Устройство удалено</b>",
            reply_markup=main_user_menu(
                callback.from_user.id
            ),
        )

    await callback.answer(
        "Устройство удалено"
    )
