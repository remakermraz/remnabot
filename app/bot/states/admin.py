from aiogram.fsm.state import State, StatesGroup


class AdminUserSearchState(StatesGroup):
    waiting_for_user_identifier = State()


class AdminExtendSubscriptionState(StatesGroup):
    waiting_for_user_identifier = State()
    waiting_for_days = State()


class AdminSetDeviceLimitState(StatesGroup):
    waiting_for_user_identifier = State()
    waiting_for_limit = State()


class AdminDeleteUserState(StatesGroup):
    waiting_for_user_identifier = State()