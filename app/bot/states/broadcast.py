from aiogram.fsm.state import State, StatesGroup


class AdminBroadcastState(StatesGroup):
    waiting_for_text = State()
    waiting_for_confirmation = State()
