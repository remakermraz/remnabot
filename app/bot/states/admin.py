from aiogram.fsm.state import State, StatesGroup


class AdminUserSearchState(StatesGroup):
    waiting_for_user_identifier = State()
