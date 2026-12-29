"""Everything the bot says. To change the wording, edit this file and restart the bot.

Texts use Telegram HTML: <b>bold</b>, <i>italic</i>. Whatever people typed goes through quote().
"""

from collections.abc import Sequence
from datetime import date, datetime
from html import escape
from zoneinfo import ZoneInfo

from bot.config import Settings
from bot.db import Booking, Contact, Service
from bot.schedule import Interval, format_intervals

WEEKDAYS = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")
WEEKDAYS_SHORT = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")
MONTHS = (
    *("января", "февраля", "марта", "апреля", "мая", "июня"),
    *("июля", "августа", "сентября", "октября", "ноября", "декабря"),
)

COMMANDS = {"start": "Главное меню", "my": "Мои записи", "id": "Мой Telegram ID"}
ADMIN_COMMANDS = {"admin": "Управление записью"}

# Buttons

BTN_BOOK = "Записаться"
BTN_MY = "Мои записи"
BTN_CONTACTS = "Адрес и телефон"
BTN_HOME = "В меню"
BTN_BACK = "Назад"
BTN_CONFIRM = "Подтвердить"
BTN_OTHER_TIME = "Другое время"
BTN_OTHER_CONTACT = "Изменить имя и телефон"
BTN_CHANGE = "Перенести или отменить"
BTN_MOVE = "Перенести"
BTN_CANCEL = "Отменить запись"
BTN_CANCEL_YES = "Да, отменить"
BTN_CANCEL_NO = "Нет, оставить"
BTN_SEND_PHONE = "Отправить мой номер"
BTN_ADMIN = "Управление"
BTN_ADMIN_BOOKINGS = "Записи по дням"
BTN_ADMIN_OPEN = "Открыть запись"
BTN_ADMIN_NEW = "Записать клиента"
BTN_ADMIN_SERVICES = "Услуги и цены"
BTN_ADMIN_HOURS = "Часы работы"
BTN_ADMIN_DAYS_OFF = "Выходные дни"
BTN_ADD_SERVICE = "Добавить услугу"
BTN_NAME = "Название"
BTN_MINUTES = "Длительность"
BTN_PRICE = "Цена"
BTN_HIDE = "Скрыть от клиентов"
BTN_SHOW = "Показать клиентам"
BTN_CLOSED = "Сделать выходным"
BTN_ADD_DAYS_OFF = "Добавить выходные"

# Client

CHOOSE_SERVICE = "Выберите услугу:"
NO_SERVICES = "Сейчас нет услуг, на которые можно записаться."
NO_BOOKINGS = "У вас нет предстоящих записей."
MY_BOOKINGS = "Ваши записи. Нажмите на нужную, чтобы перенести или отменить её."
ASK_NAME = "Как вас зовут?"
ASK_PHONE = (
    "Оставьте номер телефона: нажмите кнопку внизу или напишите его.\n\n"
    "Имя и телефон увидит только администратор, они нужны для связи по записи."
)
BAD_NAME = "Напишите имя текстом, до 60 символов."
BAD_PHONE = "Не похоже на номер телефона. Пример: +7 900 123-45-67"
THANKS = "Спасибо!"
SLOT_TAKEN = "Это время уже заняли. Выберите другое."
SERVICE_CHANGED = "Условия услуги только что изменились. Посмотрите ещё раз."
CANCELLED = "Запись отменена."
OUTDATED = "Эта кнопка устарела. Вот что доступно сейчас."
NOT_UNDERSTOOD = "Я понимаю только кнопки. Выберите, что нужно:"
FAILED = "Что-то пошло не так. Попробуйте ещё раз чуть позже."

# Admin

ADMIN_HOME = "Управление записью"
ADMIN_TOO_LATE = "Эту запись уже нельзя изменить: она прошла или отменена."
ADMIN_ASK_NAME = "Имя клиента?"
ADMIN_ASK_PHONE = "Телефон клиента? Если его нет, отправьте минус."
ASK_SERVICE_NAME = "Название услуги? До 40 символов."
ASK_SERVICE_MINUTES = "Сколько минут она длится? Число от 5 до 720."
ASK_SERVICE_PRICE = "Сколько стоит? Целое число, 0 значит бесплатно."
BAD_VALUE = "Не подходит. "
SERVICES = "Услуги. Нажмите на нужную, чтобы изменить её."
HOURS = "Часы работы. Нажмите на день, чтобы изменить."
BAD_HOURS = "Не получилось разобрать. Пример: 10:00-14:00, 15:00-19:00"
ASK_DAYS_OFF = "Какой день закрыть? Например 31.12 или сразу период: 01.01-08.01"
BAD_DAYS_OFF = "Не получилось разобрать. Напишите будущую дату 31.12 или период 01.01-08.01"
NO_DAYS_OFF = "Дополнительных выходных нет."
DAYS_OFF = "Выходные дни. Нажмите на день, чтобы снова открыть запись."
KEPT_BOOKINGS = (
    "\n\nПрежние записи остались в силе: если нужно, перенесите или отмените их в «Записях по дням»."
)
CLIENT_NOT_REACHED = "\n\nСообщить клиенту в Telegram не получилось. Свяжитесь с ним сами."

quote = escape


def day_label(day: date) -> str:
    return f"{WEEKDAYS_SHORT[day.weekday()]}, {day.day} {MONTHS[day.month - 1]}"


def when(moment: datetime, timezone: ZoneInfo) -> str:
    local = moment.astimezone(timezone)
    return f"{day_label(local.date())}, {local:%H:%M}"


def money(price: int, settings: Settings) -> str:
    return f"{price:,} {settings.currency}".replace(",", " ") if price else "бесплатно"


def service_line(service: Service, settings: Settings) -> str:
    return f"{service.name}, {service.minutes} мин, {money(service.price, settings)}"


def welcome(settings: Settings) -> str:
    return (
        f"<b>{quote(settings.business_name)}</b>\n\n"
        "Здесь можно записаться, перенести или отменить визит. Перед визитом я напомню."
    )


def contacts(settings: Settings, hours: dict[int, list[Interval]]) -> str:
    lines = [f"<b>{quote(settings.business_name)}</b>"]
    lines += [quote(line) for line in (settings.business_address, settings.business_phone) if line]
    lines.append("")
    lines += [f"{WEEKDAYS_SHORT[day]}: {_hours(intervals)}" for day, intervals in hours.items()]
    return "\n".join(lines)


def call_us(settings: Settings) -> str:
    return f" Позвоните нам: {quote(settings.business_phone)}" if settings.business_phone else ""


def choose_day(title: str) -> str:
    return f"<b>{quote(title)}</b>\n\nВыберите день:"


def choose_time(title: str, day: date) -> str:
    return f"<b>{quote(title)}</b>\n{day_label(day)}\n\nВыберите время:"


def no_free_time(settings: Settings, *, for_admin: bool = False) -> str:
    text = f"На ближайшие дни ({settings.booking_days}) свободного времени нет."
    return text if for_admin else text + call_us(settings)


def too_many(settings: Settings) -> str:
    return (
        f"Предстоящих записей может быть не больше {settings.max_active_bookings}. "
        "Отмените лишнюю в «Моих записях» или дождитесь визита."
    )


def too_late(settings: Settings) -> str:
    return f"Эту запись уже нельзя изменить через бота.{call_us(settings)}"


def summary(service: Service, moment: datetime, client: Contact, settings: Settings) -> str:
    return (
        f"Проверьте запись:\n\n<b>{when(moment, settings.timezone)}</b>\n"
        f"{quote(service_line(service, settings))}\n{_contact(client)}"
    )


def move_summary(booking: Booking, moment: datetime, settings: Settings) -> str:
    return (
        f"Перенести «{quote(booking.service_name)}»?\n\n"
        f"Было: {when(booking.starts_at, settings.timezone)}\n"
        f"Станет: <b>{when(moment, settings.timezone)}</b>"
    )


def booking_card(booking: Booking, settings: Settings, *, for_admin: bool = False) -> str:
    minutes = int(booking.length.total_seconds() // 60)
    lines = [
        f"<b>{when(booking.starts_at, settings.timezone)}</b>",
        f"{quote(booking.service_name)}, {minutes} мин, {quote(money(booking.price, settings))}",
    ]
    if for_admin:
        lines.append(_contact(booking.client))
        if booking.client.tg_id is None:
            lines.append("Записан вручную, напоминание от бота не придёт.")
        else:
            lines.append(f'<a href="tg://user?id={booking.client.tg_id}">Написать в Telegram</a>')
    elif settings.business_address:
        lines.append(quote(settings.business_address))
    if not booking.active:
        lines.append("\nЗапись отменена.")
    return "\n".join(lines)


def booked(booking: Booking, settings: Settings, *, for_admin: bool = False) -> str:
    title = "Клиент записан." if for_admin else "Вы записаны, ждём вас!"
    return f"{title}\n\n{booking_card(booking, settings, for_admin=for_admin)}"


def moved(booking: Booking, settings: Settings, *, for_admin: bool = False) -> str:
    return f"Запись перенесена.\n\n{booking_card(booking, settings, for_admin=for_admin)}"


def ask_cancel(booking: Booking, settings: Settings, *, for_admin: bool = False) -> str:
    return f"Отменить эту запись?\n\n{booking_card(booking, settings, for_admin=for_admin)}"


def reminder(booking: Booking, settings: Settings) -> str:
    return f"Напоминаем о записи:\n\n{booking_card(booking, settings)}"


# Messages the other side gets


def client_moved_by_admin(booking: Booking, old: datetime, settings: Settings) -> str:
    return (
        f"Администратор перенёс вашу запись.\n\nБыло: {when(old, settings.timezone)}\n"
        f"Стало:\n{booking_card(booking, settings)}"
    )


def client_cancelled_by_admin(booking: Booking, settings: Settings) -> str:
    return (
        f"К сожалению, запись отменена: {when(booking.starts_at, settings.timezone)}, "
        f"{quote(booking.service_name)}.{call_us(settings)}"
    )


def admin_booked(booking: Booking, settings: Settings) -> str:
    return f"Новая запись\n\n{booking_card(booking, settings, for_admin=True)}"


def admin_moved(booking: Booking, old: datetime, settings: Settings) -> str:
    return (
        f"Клиент перенёс запись\n\nБыло: {when(old, settings.timezone)}\n"
        f"Стало:\n{booking_card(booking, settings, for_admin=True)}"
    )


def admin_cancelled(booking: Booking, settings: Settings) -> str:
    return f"Клиент отменил запись\n\n{booking_card(booking, settings, for_admin=True)}"


def admin_reminder_failed(booking: Booking, settings: Settings) -> str:
    return (
        "Напоминание не дошло, скорее всего клиент заблокировал бота. Лучше позвонить.\n\n"
        f"{booking_card(booking, settings, for_admin=True)}"
    )


# Admin section


def day_title(day: date, bookings: Sequence[Booking], *, is_off: bool) -> str:
    text = f"<b>{day_label(day)}</b>"
    if is_off:
        text += "\nВыходной"
    return text + (f"\nЗаписей: {len(bookings)}" if bookings else "\nЗаписей нет")


def days_title(total: int) -> str:
    return f"Предстоящие дни с записями. Всего записей: {total}"


def booking_button(booking: Booking, timezone: ZoneInfo) -> str:
    return f"{booking.starts_at.astimezone(timezone):%H:%M} {booking.client.name}, {booking.service_name}"


def service_card(service: Service, settings: Settings) -> str:
    state = "" if service.active else "\nСкрыта от клиентов"
    return (
        f"<b>{quote(service.name)}</b>\n{service.minutes} мин, {quote(money(service.price, settings))}{state}"
    )


def hours_button(weekday: int, intervals: Sequence[Interval]) -> str:
    return f"{WEEKDAYS_SHORT[weekday]}: {_hours(intervals)}"


def ask_hours(weekday: int, intervals: Sequence[Interval]) -> str:
    return (
        f"<b>{WEEKDAYS[weekday]}</b>\nСейчас: {_hours(intervals)}\n\n"
        "Напишите часы, перерыв указывается через запятую:\n<code>10:00-14:00, 15:00-19:00</code>"
    )


def your_id(user_id: int) -> str:
    return f"Ваш Telegram ID: <code>{user_id}</code>"


def _hours(intervals: Sequence[Interval]) -> str:
    return format_intervals(intervals) or "выходной"


def _contact(client: Contact) -> str:
    return quote(f"{client.name}, {client.phone}" if client.phone else client.name)
