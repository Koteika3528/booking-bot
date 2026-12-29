import asyncio
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from bot.db import Contact, Database, Service
from bot.desk import AlreadyDone, Desk, ServiceChanged, SlotTaken, TooLate, TooManyBookings
from tests.clock import Clock
from tests.conftest import MOSCOW

ANNA = Contact("Анна", "+79000000001", 101)
BORIS = Contact("Борис", "+79000000002", 102)
WALK_IN = Contact("Вера", "")


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, day, hour, minute, tzinfo=MOSCOW)


@pytest.fixture
async def haircut(db: Database) -> Service:
    """The first service of a new database: 60 minutes."""
    return (await db.services(only_active=True))[0]


async def test_two_people_choose_one_time_at_once(desk: Desk, haircut: Service) -> None:
    crowd = [Contact(f"Гость {i}", "", 1000 + i) for i in range(20)]
    results = await asyncio.gather(
        *(desk.book(haircut, at(12, 12), guest, by_admin=False) for guest in crowd), return_exceptions=True
    )
    assert sum(not isinstance(result, Exception) for result in results) == 1
    assert sum(isinstance(result, SlotTaken) for result in results) == 19


async def test_database_refuses_overlaps_even_without_the_desk(db: Database, haircut: Service) -> None:
    now = at(11, 9)
    assert await db.add_booking(haircut, at(12, 12), ANNA, now)
    assert await db.add_booking(haircut, at(12, 11, 30), BORIS, now) is None
    assert await db.add_booking(haircut, at(12, 12, 30), BORIS, now) is None
    assert await db.add_booking(haircut, at(12, 13), BORIS, now)


async def test_two_bookings_move_to_one_time_at_once(desk: Desk, haircut: Service) -> None:
    first = await desk.book(haircut, at(12, 10), ANNA, by_admin=False)
    second = await desk.book(haircut, at(12, 11), BORIS, by_admin=False)
    results = await asyncio.gather(
        desk.move(first, at(13, 15), by_admin=False),
        desk.move(second, at(13, 15), by_admin=False),
        return_exceptions=True,
    )
    assert sorted(type(result).__name__ for result in results) == ["Booking", "SlotTaken"]


async def test_booking_may_move_onto_its_own_old_time(desk: Desk, haircut: Service) -> None:
    booking = await desk.book(haircut, at(12, 12), ANNA, by_admin=False)
    moved = await desk.move(booking, at(12, 12, 30), by_admin=False)
    assert moved.starts_at == at(12, 12, 30)
    assert moved.length == timedelta(hours=1)


async def test_double_press_does_not_look_like_a_taken_slot(desk: Desk, haircut: Service) -> None:
    results = await asyncio.gather(
        *(desk.book(haircut, at(12, 12), ANNA, by_admin=False) for _ in range(2)), return_exceptions=True
    )
    assert sorted(type(result).__name__ for result in results) == ["AlreadyDone", "Booking"]


async def test_booking_only_in_working_time(desk: Desk, db: Database, haircut: Service) -> None:
    await db.add_days_off(date(2027, 1, 13), date(2027, 1, 14))
    for wrong in (at(12, 8), at(12, 18, 30), at(12, 12, 10), at(17, 12), at(13, 12), at(14, 12), at(30, 12)):
        with pytest.raises(SlotTaken):
            await desk.book(haircut, wrong, ANNA, by_admin=False)


async def test_notice_is_required_from_clients_but_not_from_the_admin(
    desk: Desk, clock: Clock, haircut: Service
) -> None:
    clock.now = at(11, 11, 40)
    with pytest.raises(SlotTaken):
        await desk.book(haircut, at(11, 12), ANNA, by_admin=False)
    assert await desk.book(haircut, at(11, 12), WALK_IN, by_admin=True)


async def test_client_sees_only_what_was_agreed(desk: Desk, db: Database, haircut: Service) -> None:
    await db.update_service(haircut.id, price=haircut.price + 500)
    with pytest.raises(ServiceChanged):
        await desk.book(haircut, at(12, 12), ANNA, by_admin=False)


async def test_price_change_does_not_touch_existing_bookings(
    desk: Desk, db: Database, haircut: Service
) -> None:
    booking = await desk.book(haircut, at(12, 12), ANNA, by_admin=False)
    await db.update_service(haircut.id, name="Другое", minutes=30, price=1, active=False)
    assert await db.booking(booking.id) == booking


async def test_limit_of_bookings_per_client(desk: Desk, clock: Clock, haircut: Service) -> None:
    for hour in (10, 11, 12):
        await desk.book(haircut, at(12, hour), ANNA, by_admin=False)
    with pytest.raises(TooManyBookings):
        await desk.book(haircut, at(12, 13), ANNA, by_admin=False)
    clock.now = at(12, 10, 30)  # one visit is in the past now
    assert await desk.book(haircut, at(12, 13), ANNA, by_admin=False)


async def test_changes_right_before_the_visit(desk: Desk, clock: Clock, haircut: Service) -> None:
    booking = await desk.book(haircut, at(12, 12), ANNA, by_admin=False)
    clock.now = at(12, 10, 30)
    with pytest.raises(TooLate):
        await desk.cancel(booking, by_admin=False)
    with pytest.raises(TooLate):
        await desk.move(booking, at(13, 12), by_admin=False)
    await desk.move(booking, at(13, 12), by_admin=True)


async def test_past_booking_cannot_be_changed(desk: Desk, clock: Clock, haircut: Service) -> None:
    booking = await desk.book(haircut, at(12, 12), ANNA, by_admin=False)
    clock.now = at(12, 12, 5)
    with pytest.raises(TooLate):
        await desk.cancel(booking, by_admin=True)


async def test_cancelled_time_is_free_again(desk: Desk, haircut: Service) -> None:
    booking = await desk.book(haircut, at(12, 12), ANNA, by_admin=False)
    await desk.cancel(booking, by_admin=False)
    with pytest.raises(TooLate):
        await desk.cancel(booking, by_admin=False)  # the object is stale, the database knows better
    with pytest.raises(SlotTaken):
        await desk.move(booking, at(13, 12), by_admin=False)
    assert await desk.book(haircut, at(12, 12), BORIS, by_admin=False)


async def test_same_move_twice(desk: Desk, haircut: Service) -> None:
    booking = await desk.book(haircut, at(12, 12), ANNA, by_admin=False)
    moved = await desk.move(booking, at(13, 12), by_admin=False)
    with pytest.raises(AlreadyDone):
        await desk.move(moved, at(13, 12), by_admin=False)


async def test_data_survives_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "booking.db"
    first = await Database.open(path)
    service = (await first.services(only_active=True))[0]
    booking = await first.add_booking(service, at(12, 12), ANNA, at(11, 9))
    await first.set_work_hours(0, [(0, 60)])
    await first.close()

    second = await Database.open(path)
    assert booking and await second.booking(booking.id) == booking
    assert (await second.work_hours())[0] == [(0, 60)]
    assert len(await second.services(only_active=True)) == 3  # the samples are not added again
    await second.close()
