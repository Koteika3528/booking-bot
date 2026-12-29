"""SQLite storage. Times are kept as UTC unix seconds, days off as local ISO dates."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Self

import aiosqlite

from bot.schedule import Interval, Period

# Each script moves the database one version up. Never edit a released one, add a new one instead.
MIGRATIONS = [
    """
    CREATE TABLE services (
        id      INTEGER PRIMARY KEY,
        name    TEXT NOT NULL,
        minutes INTEGER NOT NULL CHECK (minutes > 0),
        price   INTEGER NOT NULL CHECK (price >= 0),
        active  INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE clients (
        tg_id INTEGER PRIMARY KEY,
        name  TEXT NOT NULL,
        phone TEXT NOT NULL
    );
    -- Name, price and contacts are copied into the booking, so later edits do not rewrite history.
    CREATE TABLE bookings (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        service_id   INTEGER NOT NULL REFERENCES services (id),
        service_name TEXT NOT NULL,
        price        INTEGER NOT NULL,
        starts_at    INTEGER NOT NULL,
        ends_at      INTEGER NOT NULL CHECK (ends_at > starts_at),
        client_id    INTEGER,             -- Telegram id, NULL if the admin booked by phone
        client_name  TEXT NOT NULL,
        client_phone TEXT NOT NULL,
        active       INTEGER NOT NULL DEFAULT 1,
        scheduled_at INTEGER NOT NULL     -- when this time was chosen: at booking or at the last move
    );
    CREATE INDEX bookings_by_time ON bookings (starts_at) WHERE active;
    CREATE TABLE sent_reminders (
        booking_id INTEGER NOT NULL REFERENCES bookings (id),
        starts_at  INTEGER NOT NULL,      -- part of the key: a moved booking is reminded of again
        hours      INTEGER NOT NULL,
        PRIMARY KEY (booking_id, starts_at, hours)
    );
    CREATE TABLE work_hours (
        weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
        opens   INTEGER NOT NULL,
        closes  INTEGER NOT NULL
    );
    CREATE TABLE days_off (day TEXT PRIMARY KEY);

    INSERT INTO services (name, minutes, price) VALUES
        ('Стрижка', 60, 1500), ('Стрижка и борода', 90, 2200), ('Консультация', 30, 0);
    INSERT INTO work_hours (weekday, opens, closes) VALUES
        (0, 600, 1140), (1, 600, 1140), (2, 600, 1140), (3, 600, 1140), (4, 600, 1140), (5, 600, 960);
    """,
]


@dataclass(frozen=True, slots=True)
class Service:
    id: int
    name: str
    minutes: int
    price: int
    active: bool


@dataclass(frozen=True, slots=True)
class Contact:
    name: str
    phone: str
    tg_id: int | None = None


@dataclass(frozen=True, slots=True)
class Booking:
    id: int
    service_id: int
    service_name: str
    price: int
    starts_at: datetime
    ends_at: datetime
    client: Contact
    active: bool
    scheduled_at: datetime

    @property
    def length(self) -> timedelta:
        return self.ends_at - self.starts_at


class Database:
    """One connection in autocommit mode.

    Updates are handled concurrently on this connection, so whatever must be atomic
    is a single SQL statement: look at add_booking and move_booking.
    """

    def __init__(self, connection: aiosqlite.Connection) -> None:
        self._db = connection

    @classmethod
    async def open(cls, path: Path | str) -> Self:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        connection = await aiosqlite.connect(path, isolation_level=None)
        connection.row_factory = aiosqlite.Row
        await connection.execute("PRAGMA foreign_keys = ON")
        database = cls(connection)
        await database._migrate()
        return database

    async def close(self) -> None:
        await self._db.close()

    async def _migrate(self) -> None:
        row = await self._one("PRAGMA user_version")
        version = int(row[0]) if row else 0
        for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
            await self._db.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {number};\nCOMMIT;")

    # Services

    async def services(self, *, only_active: bool) -> list[Service]:
        rows = await self._all("SELECT * FROM services WHERE active OR NOT ? ORDER BY id", only_active)
        return [_service(row) for row in rows]

    async def service(self, service_id: int) -> Service | None:
        row = await self._one("SELECT * FROM services WHERE id = ?", service_id)
        return _service(row) if row else None

    async def add_service(self, name: str, minutes: int, price: int) -> int:
        cursor = await self._db.execute(
            "INSERT INTO services (name, minutes, price) VALUES (?, ?, ?)", (name, minutes, price)
        )
        assert cursor.lastrowid is not None
        return cursor.lastrowid

    async def update_service(
        self,
        service_id: int,
        *,
        name: str | None = None,
        minutes: int | None = None,
        price: int | None = None,
        active: bool | None = None,
    ) -> None:
        """Change only the fields that are given."""
        await self._change(
            """UPDATE services SET name = coalesce(?, name), minutes = coalesce(?, minutes),
               price = coalesce(?, price), active = coalesce(?, active) WHERE id = ?""",
            *(name, minutes, price, active, service_id),
        )

    # Clients

    async def client(self, tg_id: int) -> Contact | None:
        row = await self._one("SELECT name, phone, tg_id FROM clients WHERE tg_id = ?", tg_id)
        return Contact(*row) if row else None

    async def save_client(self, contact: Contact) -> None:
        await self._change(
            "INSERT OR REPLACE INTO clients (tg_id, name, phone) VALUES (?, ?, ?)",
            *(contact.tg_id, contact.name, contact.phone),
        )

    # Bookings

    async def booking(self, booking_id: int) -> Booking | None:
        row = await self._one("SELECT * FROM bookings WHERE id = ?", booking_id)
        return _booking(row) if row else None

    async def bookings_between(self, start: datetime, end: datetime) -> list[Booking]:
        """Active bookings that touch the period."""
        rows = await self._all(
            "SELECT * FROM bookings WHERE active AND starts_at < ? AND ends_at > ? ORDER BY starts_at",
            *(_seconds(end), _seconds(start)),
        )
        return [_booking(row) for row in rows]

    async def client_bookings(self, tg_id: int, after: datetime) -> list[Booking]:
        rows = await self._all(
            "SELECT * FROM bookings WHERE active AND client_id = ? AND starts_at > ? ORDER BY starts_at",
            *(tg_id, _seconds(after)),
        )
        return [_booking(row) for row in rows]

    async def add_booking(
        self, service: Service, starts_at: datetime, client: Contact, now: datetime
    ) -> Booking | None:
        """Take the time, or return None if any part of it is already taken."""
        start = _seconds(starts_at)
        end = start + service.minutes * 60
        cursor = await self._db.execute(
            """INSERT INTO bookings (service_id, service_name, price, starts_at, ends_at,
                                     client_id, client_name, client_phone, scheduled_at)
               SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?
               WHERE NOT EXISTS (SELECT 1 FROM bookings WHERE active AND starts_at < ? AND ends_at > ?)""",
            (
                *(service.id, service.name, service.price, start, end),
                *(client.tg_id, client.name, client.phone, _seconds(now)),
                *(end, start),
            ),
        )
        if cursor.rowcount != 1 or cursor.lastrowid is None:
            return None
        return await self.booking(cursor.lastrowid)

    async def move_booking(self, booking: Booking, starts_at: datetime, now: datetime) -> bool:
        """Move an active booking. False if the new time is taken or the booking is gone."""
        start = _seconds(starts_at)
        end = start + int(booking.length.total_seconds())
        changed = await self._change(
            """UPDATE bookings SET starts_at = ?, ends_at = ?, scheduled_at = ?
               WHERE id = ? AND active AND NOT EXISTS (
                   SELECT 1 FROM bookings AS other
                   WHERE other.active AND other.id != bookings.id
                     AND other.starts_at < ? AND other.ends_at > ?)""",
            *(start, end, _seconds(now), booking.id, end, start),
        )
        return changed == 1

    async def cancel_booking(self, booking_id: int) -> bool:
        """False if it was cancelled before, so nobody is notified twice."""
        return await self._change("UPDATE bookings SET active = 0 WHERE id = ? AND active", booking_id) == 1

    # Reminders

    async def claim_reminder(self, booking: Booking, hours: int) -> bool:
        """Mark a reminder as sent. False if it was sent before or the booking has changed since."""
        changed = await self._change(
            """INSERT OR IGNORE INTO sent_reminders (booking_id, starts_at, hours)
               SELECT id, starts_at, ? FROM bookings WHERE id = ? AND active AND starts_at = ?""",
            *(hours, booking.id, _seconds(booking.starts_at)),
        )
        return changed == 1

    async def release_reminder(self, booking: Booking, hours: int) -> None:
        await self._change(
            "DELETE FROM sent_reminders WHERE booking_id = ? AND starts_at = ? AND hours = ?",
            *(booking.id, _seconds(booking.starts_at), hours),
        )

    # Working time

    async def work_hours(self) -> dict[int, list[Interval]]:
        """Intervals by weekday, Monday is 0. A closed day has an empty list."""
        hours: dict[int, list[Interval]] = {weekday: [] for weekday in range(7)}
        for row in await self._all("SELECT * FROM work_hours ORDER BY weekday, opens"):
            hours[row["weekday"]].append((row["opens"], row["closes"]))
        return hours

    async def set_work_hours(self, weekday: int, intervals: Iterable[Interval]) -> None:
        # The values are integers by type, so they are safe to put into the script.
        rows = "".join(
            f"INSERT INTO work_hours VALUES ({weekday:d}, {opens:d}, {closes:d});"
            for opens, closes in intervals
        )
        await self._db.executescript(
            f"BEGIN; DELETE FROM work_hours WHERE weekday = {weekday:d}; {rows} COMMIT;"
        )

    async def days_off(self, since: date) -> list[date]:
        rows = await self._all("SELECT day FROM days_off WHERE day >= ? ORDER BY day", since.isoformat())
        return [date.fromisoformat(row["day"]) for row in rows]

    async def add_days_off(self, first: date, last: date) -> None:
        days = [first + timedelta(days=shift) for shift in range((last - first).days + 1)]
        await self._db.executemany(
            "INSERT OR IGNORE INTO days_off (day) VALUES (?)", [(day.isoformat(),) for day in days]
        )

    async def remove_day_off(self, day: date) -> None:
        await self._change("DELETE FROM days_off WHERE day = ?", day.isoformat())

    async def _one(self, sql: str, *args: Any) -> aiosqlite.Row | None:
        async with self._db.execute(sql, args) as cursor:
            return await cursor.fetchone()

    async def _all(self, sql: str, *args: Any) -> Iterable[aiosqlite.Row]:
        async with self._db.execute(sql, args) as cursor:
            return await cursor.fetchall()

    async def _change(self, sql: str, *args: Any) -> int:
        async with self._db.execute(sql, args) as cursor:
            return cursor.rowcount


def busy_periods(bookings: Iterable[Booking]) -> list[Period]:
    return [(booking.starts_at, booking.ends_at) for booking in bookings]


def _seconds(moment: datetime) -> int:
    return int(moment.timestamp())


def _moment(seconds: int) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


def _service(row: aiosqlite.Row) -> Service:
    return Service(row["id"], row["name"], row["minutes"], row["price"], bool(row["active"]))


def _booking(row: aiosqlite.Row) -> Booking:
    return Booking(
        id=row["id"],
        service_id=row["service_id"],
        service_name=row["service_name"],
        price=row["price"],
        starts_at=_moment(row["starts_at"]),
        ends_at=_moment(row["ends_at"]),
        client=Contact(row["client_name"], row["client_phone"], row["client_id"]),
        active=bool(row["active"]),
        scheduled_at=_moment(row["scheduled_at"]),
    )
