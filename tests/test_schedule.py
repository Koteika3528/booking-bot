from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from bot.schedule import (
    Interval,
    Period,
    day_bounds,
    format_intervals,
    free_slots,
    parse_dates,
    parse_intervals,
)

MOSCOW = ZoneInfo("Europe/Moscow")
BERLIN = ZoneInfo("Europe/Berlin")
MONDAY = date(2027, 1, 11)


def slots(
    intervals: list[Interval],
    *,
    minutes: int = 60,
    busy: list[Period] | None = None,
    earliest: datetime = datetime(2027, 1, 1, tzinfo=UTC),
    day: date = MONDAY,
    timezone: ZoneInfo = MOSCOW,
) -> list[str]:
    found = free_slots(
        day,
        intervals,
        busy or [],
        length=timedelta(minutes=minutes),
        step=timedelta(minutes=30),
        earliest=earliest,
        timezone=timezone,
    )
    return [f"{slot.astimezone(timezone):%H:%M}" for slot in found]


def test_visit_must_end_before_closing() -> None:
    assert slots([(600, 720)]) == ["10:00", "10:30", "11:00"]


def test_visit_does_not_span_the_break() -> None:
    assert slots([(600, 690), (720, 780)]) == ["10:00", "10:30", "12:00"]


def test_taken_time_is_skipped_and_neighbours_may_touch() -> None:
    taken = (datetime(2027, 1, 11, 11, tzinfo=MOSCOW), datetime(2027, 1, 11, 12, tzinfo=MOSCOW))
    assert slots([(600, 780)], busy=[taken]) == ["10:00", "12:00"]


def test_too_early_slots_are_hidden() -> None:
    assert slots([(600, 720)], earliest=datetime(2027, 1, 11, 10, 1, tzinfo=MOSCOW)) == ["10:30", "11:00"]


def test_slots_are_in_utc() -> None:
    since, until = day_bounds(MONDAY, MOSCOW)
    assert (since, until) == (datetime(2027, 1, 10, 21, tzinfo=UTC), datetime(2027, 1, 11, 21, tzinfo=UTC))


def test_open_till_midnight() -> None:
    assert slots([(1380, 1440)], minutes=30) == ["23:00", "23:30"]


def test_day_when_clocks_change() -> None:
    # On March 28, 2027 Berlin goes from 02:00 straight to 03:00, so the day lasts 23 hours.
    assert slots([(60, 240)], day=date(2027, 3, 28), timezone=BERLIN) == ["01:00", "01:30", "03:00"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("10:00-19:00", [(600, 1140)]),
        ("9.30 – 14.00,15:00-24:00", [(570, 840), (900, 1440)]),
        ("15:00-19:00, 10:00-14:00", [(600, 840), (900, 1140)]),
    ],
)
def test_hours_are_understood(text: str, expected: list[Interval]) -> None:
    assert parse_intervals(text) == expected


@pytest.mark.parametrize(
    "text",
    ["", "10-19", "19:00-10:00", "10:00-10:00", "10:75-19:00", "10:00-25:00", "10:00-14:00, 13:00-19:00"],
)
def test_wrong_hours_are_refused(text: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        parse_intervals(text)


def test_hours_survive_a_round_trip() -> None:
    text = "09:30-14:00, 15:00-24:00"
    assert format_intervals(parse_intervals(text)) == text


@pytest.mark.parametrize(
    ("text", "first", "last"),
    [
        ("31.12", date(2027, 12, 31), date(2027, 12, 31)),
        ("10.01", date(2028, 1, 10), date(2028, 1, 10)),  # already passed this year
        ("11.01", MONDAY, MONDAY),
        ("30.12-08.01", date(2027, 12, 30), date(2028, 1, 8)),
        ("01.02.2027 - 03.02.2027", date(2027, 2, 1), date(2027, 2, 3)),
        ("29.02", date(2028, 2, 29), date(2028, 2, 29)),
    ],
)
def test_dates_are_understood(text: str, first: date, last: date) -> None:
    assert parse_dates(text, MONDAY) == (first, last)


@pytest.mark.parametrize(
    "text", ["", "завтра", "31.02", "10.01.2027", "05.02.2027-01.02.2027", "1.2-3.2-4.2"]
)
def test_wrong_dates_are_refused(text: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        parse_dates(text, MONDAY)
