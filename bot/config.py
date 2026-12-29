"""Settings. Everything comes from environment variables, see .env.example."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class ConfigError(ValueError):
    """A setting is missing or wrong. The message is meant for the owner of the bot."""


@dataclass(frozen=True, slots=True)
class Settings:
    token: str
    admin_ids: frozenset[int]
    timezone: ZoneInfo
    db_path: Path
    business_name: str
    business_address: str
    business_phone: str
    currency: str
    booking_days: int
    slot_step_minutes: int
    min_lead_minutes: int
    change_limit_minutes: int
    max_active_bookings: int
    reminder_hours: tuple[int, ...]
    api_url: str

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        token = _text(env, "BOT_TOKEN", "")
        if not token:
            raise ConfigError("BOT_TOKEN не задан. Получите токен у @BotFather и впишите его в .env")
        zone = _text(env, "TIMEZONE", "Europe/Moscow")
        try:
            timezone = ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ConfigError(f"TIMEZONE: неизвестный часовой пояс {zone!r}") from error
        return cls(
            token=token,
            admin_ids=frozenset(_numbers(env, "ADMIN_IDS", "")),
            timezone=timezone,
            db_path=Path(_text(env, "DB_PATH", "data/booking.db")),
            business_name=_text(env, "BUSINESS_NAME", "Демо-салон"),
            business_address=_text(env, "BUSINESS_ADDRESS", ""),
            business_phone=_text(env, "BUSINESS_PHONE", ""),
            currency=_text(env, "CURRENCY", "₽"),
            booking_days=_number(env, "BOOKING_DAYS", 14, low=1, high=60),
            slot_step_minutes=_number(env, "SLOT_STEP_MINUTES", 30, low=15, high=240),
            min_lead_minutes=_number(env, "MIN_LEAD_MINUTES", 60, low=0, high=10_080),
            change_limit_minutes=_number(env, "CHANGE_LIMIT_MINUTES", 120, low=0, high=10_080),
            max_active_bookings=_number(env, "MAX_ACTIVE_BOOKINGS", 3, low=1, high=50),
            reminder_hours=tuple(_numbers(env, "REMINDER_HOURS", "24,2")),
            api_url=_text(env, "TELEGRAM_API_URL", ""),
        )


def _text(env: Mapping[str, str], name: str, default: str) -> str:
    return env.get(name, "").strip() or default


def _number(env: Mapping[str, str], name: str, default: int, *, low: int, high: int) -> int:
    raw = _text(env, name, str(default))
    if not raw.isdecimal() or not low <= int(raw) <= high:
        raise ConfigError(f"{name}: нужно целое число от {low} до {high}, а не {raw!r}")
    return int(raw)


def _numbers(env: Mapping[str, str], name: str, default: str) -> list[int]:
    parts = [part.strip() for part in _text(env, name, default).split(",") if part.strip()]
    if not all(part.isdecimal() and int(part) > 0 for part in parts):
        raise ConfigError(f"{name}: нужны положительные числа через запятую")
    return [int(part) for part in parts]
