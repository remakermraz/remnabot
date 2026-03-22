from aiogram import Bot
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats, BotCommandScopeChat

from app.config import settings


async def set_main_commands(bot: Bot) -> None:
    user_commands = [
        BotCommand(command="start", description="Старт"),
        BotCommand(command="profile", description="Профиль"),
        BotCommand(command="devices", description="Устройства"),
        BotCommand(command="traffic", description="Трафик"),
    ]

    admin_commands = [
        *user_commands,
        BotCommand(command="admin", description="Админка"),
    ]

    await bot.set_my_commands(
        user_commands,
        scope=BotCommandScopeAllPrivateChats(),
    )

    for admin_id in settings.admin_ids:
        await bot.set_my_commands(
            admin_commands,
            scope=BotCommandScopeChat(chat_id=admin_id),
        )