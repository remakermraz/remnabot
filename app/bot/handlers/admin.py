from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.keyboards.admin import admin_menu
from app.bot.states.admin import (
    AdminDeleteUserState,
    AdminExtendSubscriptionState,
    AdminSetDeviceLimitState,
    AdminUserSearchState,
)
from app.config import settings

router = Router()


def _is_admin(user_id: int) -> bool:
    return user_id in settings.admin_ids


@router.message(Command("admin"))
async def admin_cmd(message: Message) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("У вас нет доступа.")
        return

    await message.answer("Админ-панель:", reply_markup=admin_menu())


@router.callback_query(F.data == "admin:find_user")
async def admin_find_user(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await state.set_state(AdminUserSearchState.waiting_for_user_identifier)
    await callback.message.answer("Отправьте Telegram ID, username или внутренний ID пользователя.")
    await callback.answer()


@router.callback_query(F.data == "admin:extend_sub")
async def admin_extend_sub(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await state.set_state(AdminExtendSubscriptionState.waiting_for_user_identifier)
    await callback.message.answer("Кого продлить? Отправьте ID/username.")
    await callback.answer()


@router.callback_query(F.data == "admin:set_device_limit")
async def admin_set_limit(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await state.set_state(AdminSetDeviceLimitState.waiting_for_user_identifier)
    await callback.message.answer("Для какого пользователя изменить лимит устройств?")
    await callback.answer()


@router.callback_query(F.data == "admin:user_info")
async def admin_user_info(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await state.set_state(AdminUserSearchState.waiting_for_user_identifier)
    await callback.message.answer("Отправьте ID/username пользователя для просмотра.")
    await callback.answer()


@router.callback_query(F.data == "admin:delete_user")
async def admin_delete_user(callback: CallbackQuery, state: FSMContext) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await state.set_state(AdminDeleteUserState.waiting_for_user_identifier)
    await callback.message.answer("Отправьте ID/username пользователя для удаления.")
    await callback.answer()