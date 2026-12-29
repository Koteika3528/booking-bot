"""What the buttons carry. Telegram allows 64 bytes, and old buttons live forever,
so a button holds ids only and handlers look at the current data."""

from datetime import UTC, date, datetime
from enum import StrEnum

from aiogram.filters.callback_data import CallbackData


class Menu(CallbackData, prefix="menu"):
    """Main menu of the client."""

    to: str  # home, services, bookings, contacts


class Mine(CallbackData, prefix="mine"):
    """Something about a client's own booking."""

    action: str  # view, cancel, cancel_yes
    booking_id: int


class Step(StrEnum):
    DAYS = "d"
    TIMES = "t"
    SUMMARY = "s"
    CONTACT = "c"
    DONE = "ok"


class Pick(CallbackData, prefix="pick"):
    """Choosing a time, for a new booking or (with booking_id) for moving one."""

    step: Step
    service_id: int = 0
    booking_id: int = 0
    day: int = 0  # date.toordinal()
    start: int = 0  # unix seconds
    # What the client saw on the summary, to notice if the admin has changed it since.
    minutes: int = 0
    price: int = 0

    @property
    def date(self) -> date:
        return date.fromordinal(self.day)

    @property
    def moment(self) -> datetime:
        return datetime.fromtimestamp(self.start, UTC)


class AdminPick(Pick, prefix="apick"):
    """The same steps done by the admin. The separate prefix leads to the admin router only."""


class Admin(CallbackData, prefix="adm"):
    """Admin section. `id` is a booking, a service, a weekday or a day, depending on the action."""

    action: str
    id: int = 0
