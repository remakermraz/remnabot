from datetime import datetime, timedelta, timezone

from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import Message

from app.bot.keyboards.user import main_user_menu
from app.db.session import SessionLocal
from app.services.users import UserService

router = Router()


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    # Например, даём стартовый срок на 30 дней
    expire_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat().replace("+00:00", "Z")

    async with SessionLocal() as session:
        service = UserService(session)
        await service.ensure_remnawave_user(
            tg_user_id=message.from_user.id,
            username=message.from_user.username,
            full_name=message.from_user.full_name,
            expire_at=expire_at,
            traffic_limit_bytes=0,   # 0 = безлимит
            hwid_device_limit=1,     # можно поменять
        )

    await message.answer(
        "Добро пожаловать.\n\n"
        "Ваш профиль подготовлен. Можно получить подписку, посмотреть устройства и трафик.",
        reply_markup=main_user_menu(),
    )