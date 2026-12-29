from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest
from aiogram import Bot
from aiogram.exceptions import (
    TelegramForbiddenError,
    TelegramNetworkError,
)

from bot.db import Booking, Contact, Database
from bot.desk import Desk
from bot.reminders import send_due
from tests.clock import Clock
from tests.conftest import MOSCOW
from tests.telegram import FakeSession, Person

type Book = Callable[..., Any]


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, day, hour, minute, tzinfo=MOSCOW)


@pytest.fixture
def book(desk: Desk, db: Database) -> Book:
    async def book(start: datetime, tg_id: int | None = 101) -> Booking:
        service = (await db.services(only_active=True))[0]
        return await desk.book(service, start, Contact("Анна", "+79000000001", tg_id), by_admin=True)

    return book


async def test_both_reminders_come_once(bot: Bot, desk: Desk, clock: Clock, anna: Person, book: Book) -> None:
    await book(at(13, 12))
    sent = []
    for now in (
        at(12, 11, 59),
        at(12, 12),
        at(12, 12, 1),
        at(13, 9, 59),
        at(13, 10),
        at(13, 10, 1),
        at(13, 13),
    ):
        clock.now = now
        sent.append(await send_due(bot, desk))
    assert sent == [0, 1, 0, 0, 1, 0, 0]
    assert "ср, 13 января, 12:00" in anna.text


async def test_restart_does_not_repeat_reminders(
    bot: Bot, desk: Desk, clock: Clock, book: Book, telegram: FakeSession
) -> None:
    await book(at(13, 12))
    clock.now = at(12, 12)
    assert await send_due(bot, desk) == 1
    reopened = await Database.open(desk.settings.db_path)
    assert await send_due(bot, Desk(reopened, desk.settings, clock)) == 0
    await reopened.close()


async def test_after_downtime_only_the_latest_reminder_is_sent(
    bot: Bot, desk: Desk, clock: Clock, book: Book
) -> None:
    await book(at(13, 12))
    clock.now = at(13, 11)  # the bot was down for a day, both are overdue
    assert await send_due(bot, desk) == 1
    assert await send_due(bot, desk) == 0


async def test_late_booking_skips_the_early_reminder(bot: Bot, desk: Desk, clock: Clock, book: Book) -> None:
    await book(at(11, 15))  # six hours ahead
    assert await send_due(bot, desk) == 0
    clock.now = at(11, 13)
    assert await send_due(bot, desk) == 1


async def test_moved_booking_is_reminded_of_at_the_new_time(
    bot: Bot, desk: Desk, clock: Clock, anna: Person, book: Book
) -> None:
    booking = await book(at(13, 12))
    clock.now = at(12, 12)
    assert await send_due(bot, desk) == 1
    await desk.move(booking, at(15, 12), by_admin=True)
    clock.now = at(13, 10)
    assert await send_due(bot, desk) == 0
    clock.now = at(14, 12)
    assert await send_due(bot, desk) == 1
    assert "15 января" in anna.text


async def test_no_reminder_for_cancelled_and_manual_bookings(
    bot: Bot, desk: Desk, clock: Clock, book: Book
) -> None:
    await desk.cancel(await book(at(13, 12)), by_admin=True)
    await book(at(13, 13), None)
    clock.now = at(12, 13)
    assert await send_due(bot, desk) == 0


async def test_booking_cancelled_at_the_last_moment(desk: Desk, db: Database, book: Book) -> None:
    booking = await book(at(13, 12))
    await desk.cancel(booking, by_admin=True)
    assert not await db.claim_reminder(booking, 24)  # `booking` was read before it was cancelled


async def test_client_who_blocked_the_bot(
    bot: Bot, desk: Desk, clock: Clock, admin: Person, book: Book, telegram: FakeSession
) -> None:
    await book(at(13, 12))
    await book(at(13, 13), 102)
    telegram.failures[101] = TelegramForbiddenError
    clock.now = at(12, 13)
    assert await send_due(bot, desk) == 1  # the others still get theirs
    assert "Напоминание не дошло" in admin.text
    assert "+79000000001" in admin.text
    assert await send_due(bot, desk) == 0
    assert len(admin.chat) == 1


async def test_reminder_is_retried_when_telegram_is_unreachable(
    bot: Bot, desk: Desk, clock: Clock, admin: Person, book: Book, telegram: FakeSession
) -> None:
    await book(at(13, 12))
    clock.now = at(12, 12)
    telegram.failures[101] = TelegramNetworkError
    assert await send_due(bot, desk) == 0
    assert not admin.chat
    telegram.failures.clear()
    assert await send_due(bot, desk) == 1
