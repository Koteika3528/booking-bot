"""Reminders before a visit.

What was sent is kept in the database, so a restart neither loses nor repeats a reminder.
"""

import asyncio
import logging
from datetime import datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)

from bot import texts
from bot.callbacks import Pick
from bot.db import Booking
from bot.desk import Desk
from bot.handlers.picking import change_button, notify_admins
from bot.ui import keyboard

log = logging.getLogger(__name__)

CHECK_EVERY_SECONDS = 30


def due_reminder(booking: Booking, hours: tuple[int, ...], now: datetime) -> int | None:
    """Which reminder (in hours before the visit) should be out by now, if any.

    After a long downtime several may be due: only the latest one still makes sense.
    A booking made three hours ahead gets no 24-hour reminder.
    """
    if booking.starts_at <= now:
        return None
    due = [
        before
        for before in hours
        if booking.scheduled_at <= booking.starts_at - timedelta(hours=before) <= now
    ]
    return min(due, default=None)


async def send_due(bot: Bot, desk: Desk) -> int:
    """Send everything that is due and return how many reminders were delivered."""
    hours, now = desk.settings.reminder_hours, desk.now()
    delivered = 0
    # The end of the period is exclusive, hence the extra second.
    horizon = now + timedelta(hours=max(hours, default=0), seconds=1)
    for booking in await desk.db.bookings_between(now, horizon):
        before = due_reminder(booking, hours, now)
        if before is None or booking.client.tg_id is None:
            continue
        # Claimed first and sent second: if the bot is killed in between, one reminder
        # is lost, which is better than sending it again after every restart.
        if not await desk.db.claim_reminder(booking, before):
            continue
        try:
            await bot.send_message(
                booking.client.tg_id,
                texts.reminder(booking, desk.settings),
                reply_markup=keyboard(change_button(booking, Pick)),
            )
            delivered += 1
        except (TelegramNetworkError, TelegramServerError, TelegramRetryAfter) as error:
            log.warning("Reminder for booking %s will be retried: %s", booking.id, error)
            await desk.db.release_reminder(booking, before)
        except TelegramAPIError as error:  # the client has blocked the bot or deleted the account
            log.warning("Reminder for booking %s was not delivered: %s", booking.id, error)
            await notify_admins(desk, bot, booking, texts.admin_reminder_failed(booking, desk.settings))
    return delivered


async def run(bot: Bot, desk: Desk) -> None:
    while True:
        try:
            await send_due(bot, desk)
        except Exception:
            log.exception("Reminders failed, the next attempt is in %s seconds", CHECK_EVERY_SECONDS)
        await asyncio.sleep(CHECK_EVERY_SECONDS)
