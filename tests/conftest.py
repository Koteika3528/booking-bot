from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties

from bot.app import build_dispatcher
from bot.config import Settings
from bot.db import Database
from bot.desk import Desk
from tests.clock import Clock
from tests.telegram import FakeSession, Person

ADMIN_ID = 1
MOSCOW = ZoneInfo("Europe/Moscow")


@pytest.fixture
def clock() -> Clock:
    """Monday, January 11, 2027, 9:00 in Moscow: the salon opens in an hour."""
    return Clock(datetime(2027, 1, 11, 9, 0, tzinfo=MOSCOW))


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    settings = Settings.from_env({"BOT_TOKEN": "1:test", "ADMIN_IDS": str(ADMIN_ID)})
    return replace(settings, business_phone="+7 900 000-00-00", db_path=tmp_path / "booking.db")


@pytest.fixture
async def db(settings: Settings) -> AsyncIterator[Database]:
    database = await Database.open(settings.db_path)
    yield database
    await database.close()


@pytest.fixture
def desk(db: Database, settings: Settings, clock: Clock) -> Desk:
    return Desk(db, settings, clock)


@pytest.fixture
def telegram(clock: Clock) -> FakeSession:
    return FakeSession(clock)


@pytest.fixture
def bot(telegram: FakeSession) -> Bot:
    return Bot("1:test", session=telegram, default=DefaultBotProperties(parse_mode="HTML"))


@pytest.fixture
def dispatcher(desk: Desk) -> Dispatcher:
    return build_dispatcher(desk)


@pytest.fixture
def person(bot: Bot, telegram: FakeSession, dispatcher: Dispatcher) -> Callable[[int], Person]:
    return lambda user_id: Person(bot, telegram, dispatcher, user_id)


@pytest.fixture
def admin(person: Callable[[int], Person]) -> Person:
    return person(ADMIN_ID)


@pytest.fixture
def anna(person: Callable[[int], Person]) -> Person:
    return person(101)


@pytest.fixture
def boris(person: Callable[[int], Person]) -> Person:
    return person(102)
