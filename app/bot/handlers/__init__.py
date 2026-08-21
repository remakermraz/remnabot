from aiogram import Dispatcher

from app.bot.handlers.start import router as start_router
from app.bot.handlers.purchase import router as purchase_router
from app.bot.handlers.user import router as user_router
from app.bot.handlers.admin import router as admin_router


def register_handlers(dp: Dispatcher) -> None:
    dp.include_router(start_router)
    dp.include_router(purchase_router)
    dp.include_router(user_router)
    dp.include_router(admin_router)
