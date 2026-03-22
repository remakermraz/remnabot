from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.bot.keyboards.user import devices_menu, main_user_menu, subscription_menu
from app.db.session import SessionLocal
from app.services.devices import DeviceService
from app.services.subscriptions import SubscriptionService
from app.utils.dates import format_dt
from app.utils.formatters import format_bytes

router = Router()


def format_optional_bytes(value: int | None) -> str:
    if value is None:
        return "—"
    return format_bytes(value)


@router.message(Command("profile"))
async def profile_cmd(message: Message) -> None:
    async with SessionLocal() as session:
        service = SubscriptionService(session)
        summary = await service.get_subscription_summary_for_tg_user(
            tg_user_id=message.from_user.id,
        )

    text = (
        f"👤 <b>Профиль</b>\n\n"
        f"Логин: <code>{summary['username'] or '—'}</code>\n"
        f"Статус: <b>{summary['status'] or '—'}</b>\n"
        f"Срок действия: <b>{format_dt(summary['expire_at'])}</b>\n"
        f"Лимит трафика: <b>{format_bytes(summary['traffic_limit_bytes'])}</b>\n"
        f"Использовано: <b>{format_bytes(summary['used_traffic_bytes'])}</b>\n"
        f"Лимит устройств: <b>{summary['device_limit'] if summary['device_limit'] is not None else '—'}</b>"
    )
    await message.answer(
        text,
        reply_markup=main_user_menu(message.from_user.id),
    )


@router.message(Command("devices"))
async def devices_cmd(message: Message) -> None:
    async with SessionLocal() as session:
        service = DeviceService(session)
        summary = await service.get_devices_summary(tg_user_id=message.from_user.id)

    if not summary["devices"]:
        await message.answer(
            "У вас пока нет зарегистрированных устройств.",
            reply_markup=devices_menu(),
        )
        return

    lines = ["📱 <b>Мои устройства</b>\n"]
    for index, device in enumerate(summary["devices"], start=1):
        lines.append(
            f"{index}. <b>{device.get('device_name') or 'Без названия'}</b>\n"
            f"   HWID: <code>{device.get('hwid')}</code>\n"
            f"   Платформа: {device.get('platform') or '—'}\n"
            f"   Последняя активность: {format_dt(device.get('last_seen_at'))}\n"
            f"   Трафик: {format_optional_bytes(device.get('used_bytes'))}\n"
        )

    await message.answer(
        "\n".join(lines),
        reply_markup=devices_menu(),
    )


@router.message(Command("traffic"))
async def traffic_cmd(message: Message) -> None:
    async with SessionLocal() as session:
        sub_service = SubscriptionService(session)
        dev_service = DeviceService(session)

        subscription = await sub_service.get_subscription_summary_for_tg_user(
            tg_user_id=message.from_user.id,
        )
        devices = await dev_service.get_devices_summary(
            tg_user_id=message.from_user.id,
        )

    lines = [
        "📊 <b>Трафик</b>\n",
        f"Общий использованный трафик: <b>{format_bytes(subscription['used_traffic_bytes'])}</b>",
        f"Лимит трафика: <b>{format_bytes(subscription['traffic_limit_bytes'])}</b>",
        "",
        "По устройствам:",
    ]

    if not devices["devices"]:
        lines.append("— устройств пока нет")
    else:
        for index, device in enumerate(devices["devices"], start=1):
            lines.append(
                f"{index}. <b>{device.get('device_name') or 'Без названия'}</b> — {format_optional_bytes(device.get('used_bytes'))}"
            )

    await message.answer(
        "\n".join(lines),
        reply_markup=main_user_menu(message.from_user.id),
    )


@router.callback_query(F.data == "user:menu")
async def user_menu_callback(callback: CallbackQuery) -> None:
    await callback.message.edit_text(
        "Главное меню:",
        reply_markup=main_user_menu(callback.from_user.id),
    )
    await callback.answer()


@router.callback_query(F.data == "user:get_subscription")
async def get_subscription_callback(callback: CallbackQuery) -> None:
    async with SessionLocal() as session:
        service = SubscriptionService(session)
        url = await service.get_subscription_url_for_tg_user(
            tg_user_id=callback.from_user.id,
            username=callback.from_user.username,
            full_name=callback.from_user.full_name,
        )

    await callback.message.edit_text(
        "📦 <b>Ваша подписка</b>\n\n"
        "Нажмите кнопку ниже, чтобы открыть страницу подписки.",
        reply_markup=subscription_menu(url, callback.from_user.id),
    )
    await callback.answer()

@router.callback_query(F.data == "user:devices")
async def devices_callback(callback: CallbackQuery) -> None:
    async with SessionLocal() as session:
        service = DeviceService(session)
        summary = await service.get_devices_summary(tg_user_id=callback.from_user.id)

    if not summary["devices"]:
        text = "У вас пока нет зарегистрированных устройств."
    else:
        parts = ["📱 <b>Мои устройства</b>\n"]
        for index, device in enumerate(summary["devices"], start=1):
            parts.append(
                f"{index}. <b>{device.get('device_name') or 'Без названия'}</b>\n"
                f"   HWID: <code>{device.get('hwid')}</code>\n"
                f"   Платформа: {device.get('platform') or '—'}\n"
                f"   Последняя активность: {format_dt(device.get('last_seen_at'))}\n"
                f"   Трафик: {format_optional_bytes(device.get('used_bytes'))}\n"
            )
        text = "\n".join(parts)

    await callback.message.edit_text(text, reply_markup=devices_menu())
    await callback.answer()


@router.callback_query(F.data == "user:traffic")
async def traffic_callback(callback: CallbackQuery) -> None:
    async with SessionLocal() as session:
        sub_service = SubscriptionService(session)
        dev_service = DeviceService(session)

        subscription = await sub_service.get_subscription_summary_for_tg_user(
            tg_user_id=callback.from_user.id,
        )
        devices = await dev_service.get_devices_summary(
            tg_user_id=callback.from_user.id,
        )

    lines = [
        "📊 <b>Трафик</b>\n",
        f"Общий использованный трафик: <b>{format_bytes(subscription['used_traffic_bytes'])}</b>",
        f"Лимит трафика: <b>{format_bytes(subscription['traffic_limit_bytes'])}</b>",
        "",
        "По устройствам:",
    ]

    if not devices["devices"]:
        lines.append("— устройств пока нет")
    else:
        for index, device in enumerate(devices["devices"], start=1):
            lines.append(
                f"{index}. <b>{device.get('device_name') or 'Без названия'}</b> — {format_optional_bytes(device.get('used_bytes'))}"
            )

    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=main_user_menu(callback.from_user.id),
    )
    await callback.answer()


@router.callback_query(F.data == "user:profile")
async def profile_callback(callback: CallbackQuery) -> None:
    async with SessionLocal() as session:
        service = SubscriptionService(session)
        summary = await service.get_subscription_summary_for_tg_user(
            tg_user_id=callback.from_user.id,
        )

    text = (
        f"👤 <b>Профиль</b>\n\n"
        f"Логин: <code>{summary['username'] or '—'}</code>\n"
        f"Статус: <b>{summary['status'] or '—'}</b>\n"
        f"Срок действия: <b>{format_dt(summary['expire_at'])}</b>\n"
        f"Лимит трафика: <b>{format_bytes(summary['traffic_limit_bytes'])}</b>\n"
        f"Использовано: <b>{format_bytes(summary['used_traffic_bytes'])}</b>\n"
        f"Лимит устройств: <b>{summary['device_limit'] if summary['device_limit'] is not None else '—'}</b>"
    )

    await callback.message.edit_text(
        text,
        reply_markup=main_user_menu(callback.from_user.id),
    )
    await callback.answer()