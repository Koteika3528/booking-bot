"""Working hours and free time. Pure functions: no database, no Telegram."""

import re
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

type Interval = tuple[int, int]
"""Start and end of work in minutes since midnight, local time."""
type Period = tuple[datetime, datetime]
"""A taken stretch of time, in UTC."""

MINUTES_IN_DAY = 24 * 60
_INTERVAL = re.compile(r"(\d{1,2})[:.](\d{2})\s*[-–—]\s*(\d{1,2})[:.](\d{2})")
_DATE = re.compile(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?")


def parse_intervals(text: str) -> list[Interval]:
    """Read "10:00-14:00, 15:00-19:00". Raise ValueError if it makes no sense."""
    intervals: list[Interval] = []
    for part in text.split(","):
        match = _INTERVAL.fullmatch(part.strip())
        if not match:
            raise ValueError(f"not an interval: {part!r}")
        h1, m1, h2, m2 = map(int, match.groups())
        start, end = h1 * 60 + m1, h2 * 60 + m2
        if m1 > 59 or m2 > 59 or not start < end <= MINUTES_IN_DAY:
            raise ValueError(f"impossible interval: {part!r}")
        intervals.append((start, end))
    intervals.sort()
    if any(left[1] > right[0] for left, right in pairwise(intervals)):
        raise ValueError("intervals overlap")
    return intervals


def format_intervals(intervals: Iterable[Interval]) -> str:
    return ", ".join(
        f"{start // 60:02}:{start % 60:02}-{end // 60:02}:{end % 60:02}" for start, end in intervals
    )


def parse_dates(text: str, today: date) -> tuple[date, date]:
    """Read "31.12", "31.12.2027" or a range "01.01-08.01". Without a year take the next such day."""
    parts = [part.strip() for part in re.split(r"[-–—]", text)]
    if len(parts) > 2:
        raise ValueError(f"not a date or a range: {text!r}")
    first = _parse_date(parts[0], today)
    last = _parse_date(parts[-1], first)
    if first < today or not timedelta(0) <= last - first <= timedelta(days=366):
        raise ValueError(f"impossible dates: {text!r}")
    return first, last


def _parse_date(text: str, not_before: date) -> date:
    match = _DATE.fullmatch(text)
    if not match:
        raise ValueError(f"not a date: {text!r}")
    day, month, year = match.groups()
    if year:
        return date(int(year), int(month), int(day))
    # Four years ahead is enough to meet February 29.
    for candidate in range(not_before.year, not_before.year + 5):
        try:
            found = date(candidate, int(month), int(day))
        except ValueError:
            continue
        if found >= not_before:
            return found
    raise ValueError(f"no such day: {text!r}")


def day_bounds(day: date, timezone: ZoneInfo) -> Period:
    """Midnight to midnight of a local day, in UTC."""
    return _to_utc(day, 0, timezone), _to_utc(day, MINUTES_IN_DAY, timezone)


def free_slots(
    day: date,
    intervals: Iterable[Interval],
    busy: Sequence[Period],
    *,
    length: timedelta,
    step: timedelta,
    earliest: datetime,
    timezone: ZoneInfo,
) -> list[datetime]:
    """Start times (UTC) at which a visit of this length fits into the day."""
    slots = []
    for opens, closes in intervals:
        start, end = _to_utc(day, opens, timezone), _to_utc(day, closes, timezone)
        while start + length <= end:
            overlaps = any(start < taken_to and start + length > taken_from for taken_from, taken_to in busy)
            if start >= earliest and not overlaps:
                slots.append(start)
            start += step
    return slots


def _to_utc(day: date, minutes: int, timezone: ZoneInfo) -> datetime:
    if minutes == MINUTES_IN_DAY:
        day, minutes = day + timedelta(days=1), 0
    return datetime.combine(day, time(minutes // 60, minutes % 60), timezone).astimezone(UTC)
