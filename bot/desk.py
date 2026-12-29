"""The reception desk: every rule about who may book, move and cancel what and when."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from bot.config import Settings
from bot.db import Booking, Contact, Database, Service, busy_periods
from bot.schedule import day_bounds, free_slots


class DeskError(Exception):
    """The request cannot be fulfilled. Subclasses tell why."""


class SlotTaken(DeskError):
    """Somebody has taken the time, or it is no longer working time."""


class ServiceChanged(DeskError):
    """The service was hidden, or its price or length is not what the client saw."""


class TooManyBookings(DeskError):
    """The client has reached the limit of upcoming bookings."""


class TooLate(DeskError):
    """The visit is too close, in the past or already cancelled."""


class AlreadyDone(DeskError):
    """The same button was pressed twice; the first press did the job."""

    def __init__(self, booking: Booking) -> None:
        self.booking = booking


def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


class Desk:
    def __init__(self, db: Database, settings: Settings, clock: Callable[[], datetime] = utc_now) -> None:
        self.db = db
        self.settings = settings
        self.now = clock

    def today(self) -> date:
        return self.now().astimezone(self.settings.timezone).date()

    async def free_times(
        self, length: timedelta, *, by_admin: bool, moving: Booking | None = None
    ) -> dict[date, list[datetime]]:
        """Free start times for every bookable day, days without any are left out.

        The admin may book at the last minute, clients have to leave some notice.
        """
        settings = self.settings
        lead = timedelta(0) if by_admin else timedelta(minutes=settings.min_lead_minutes)
        today = self.today()
        days = [today + timedelta(days=shift) for shift in range(settings.booking_days)]
        hours = await self.db.work_hours()
        days_off = set(await self.db.days_off(today))
        since, _ = day_bounds(days[0], settings.timezone)
        _, until = day_bounds(days[-1], settings.timezone)
        bookings = await self.db.bookings_between(since, until)
        busy = busy_periods(booking for booking in bookings if not moving or booking.id != moving.id)

        result = {}
        for day in days:
            if day in days_off:
                continue
            slots = free_slots(
                day,
                hours[day.weekday()],
                busy,
                length=length,
                step=timedelta(minutes=settings.slot_step_minutes),
                earliest=self.now() + lead,
                timezone=settings.timezone,
            )
            if moving:
                slots = [slot for slot in slots if slot != moving.starts_at]
            if slots:
                result[day] = slots
        return result

    async def _is_free(
        self, start: datetime, length: timedelta, *, by_admin: bool, moving: Booking | None = None
    ) -> bool:
        times = await self.free_times(length, by_admin=by_admin, moving=moving)
        return start in times.get(start.astimezone(self.settings.timezone).date(), [])

    async def check_limit(self, tg_id: int) -> None:
        upcoming = await self.db.client_bookings(tg_id, self.now())
        if len(upcoming) >= self.settings.max_active_bookings:
            raise TooManyBookings

    async def book(self, seen: Service, start: datetime, client: Contact, *, by_admin: bool) -> Booking:
        """Book the service as the client saw it on the summary screen."""
        await self._check_repeat(seen, start, client)
        if await self.db.service(seen.id) != seen or not seen.active:
            raise ServiceChanged
        if not by_admin and client.tg_id is not None:
            await self.check_limit(client.tg_id)
        if not await self._is_free(start, timedelta(minutes=seen.minutes), by_admin=by_admin):
            raise SlotTaken
        # Another client may take the time between the check above and this line,
        # so the database checks for overlaps once more in the same statement.
        booking = await self.db.add_booking(seen, start, client, self.now())
        if booking is None:
            await self._check_repeat(seen, start, client)
            raise SlotTaken
        return booking

    async def _check_repeat(self, service: Service, start: datetime, client: Contact) -> None:
        for booking in await self.db.bookings_between(start, start + timedelta(minutes=service.minutes)):
            if (booking.service_id, booking.starts_at, booking.client) == (service.id, start, client):
                raise AlreadyDone(booking)

    def may_change(self, booking: Booking, *, by_admin: bool) -> bool:
        notice = timedelta(0) if by_admin else timedelta(minutes=self.settings.change_limit_minutes)
        return booking.active and booking.starts_at > self.now() + notice

    async def move(self, booking: Booking, start: datetime, *, by_admin: bool) -> Booking:
        if booking.starts_at == start and booking.active:
            raise AlreadyDone(booking)
        if not self.may_change(booking, by_admin=by_admin):
            raise TooLate
        if not await self._is_free(start, booking.length, by_admin=by_admin, moving=booking):
            raise SlotTaken
        if not await self.db.move_booking(booking, start, self.now()):
            raise SlotTaken
        moved = await self.db.booking(booking.id)
        assert moved is not None  # bookings are never deleted
        return moved

    async def cancel(self, booking: Booking, *, by_admin: bool) -> None:
        if not self.may_change(booking, by_admin=by_admin) or not await self.db.cancel_booking(booking.id):
            raise TooLate
