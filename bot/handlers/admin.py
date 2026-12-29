"""Admin section. The filter sits on the router, so no handler here can be reached by anyone else."""

from datetime import date, timedelta
from itertools import groupby

from aiogram import Bot, F, Router
from aiogram.filters import Command, Filter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, TelegramObject, User

from bot import texts
from bot.callbacks import Admin, AdminPick, Menu, Step
from bot.db import Booking, Service
from bot.desk import Desk, TooLate
from bot.handlers import picking
from bot.handlers.picking import AdminContactForm
from bot.schedule import day_bounds, parse_dates, parse_intervals
from bot.ui import Button, Screen, keyboard, notify, show

HOME: Button = (texts.BTN_HOME, Admin(action="home"))


class ServiceForm(StatesGroup):
    """A new service goes through all three. Editing asks for one and stops."""

    name = State()
    minutes = State()
    price = State()


class HoursForm(StatesGroup):
    hours = State()


class DaysOffForm(StatesGroup):
    dates = State()


class IsAdmin(Filter):
    async def __call__(self, event: TelegramObject, desk: Desk, event_from_user: User | None = None) -> bool:
        return event_from_user is not None and event_from_user.id in desk.settings.admin_ids


def home_screen() -> Screen:
    return Screen(
        texts.ADMIN_HOME,
        keyboard(
            (texts.BTN_ADMIN_BOOKINGS, Admin(action="days")),
            (texts.BTN_ADMIN_NEW, Admin(action="new")),
            (texts.BTN_ADMIN_SERVICES, Admin(action="services")),
            (texts.BTN_ADMIN_HOURS, Admin(action="hours")),
            (texts.BTN_ADMIN_DAYS_OFF, Admin(action="days_off")),
        ),
    )


async def on_admin(message: Message, state: FSMContext) -> None:
    await state.clear()
    await show(message, home_screen())


async def on_home(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await show(callback, home_screen())


async def on_new(callback: CallbackQuery, state: FSMContext, desk: Desk) -> None:
    await state.clear()  # forget the contact of the previous client
    await show(callback, await picking.services_screen(desk, AdminPick))


# Bookings


async def on_days(callback: CallbackQuery, desk: Desk) -> None:
    """Today and every later day that has bookings."""
    timezone, today = desk.settings.timezone, desk.today()
    since, _ = day_bounds(today, timezone)
    bookings = await desk.db.bookings_between(since, since + timedelta(days=366))
    by_day = groupby(bookings, key=lambda booking: booking.starts_at.astimezone(timezone).date())
    counts = {today: 0} | {day: len(list(group)) for day, group in by_day}
    buttons = [
        (f"{texts.day_label(day)}: {count}", Admin(action="day", id=day.toordinal()))
        for day, count in sorted(counts.items())
    ]
    await show(callback, Screen(texts.days_title(len(bookings)), keyboard(*buttons, width=2, footer=[HOME])))


async def on_day(callback: CallbackQuery, callback_data: Admin, desk: Desk) -> None:
    day = date.fromordinal(callback_data.id)
    bookings = await desk.db.bookings_between(*day_bounds(day, desk.settings.timezone))
    buttons = [
        (texts.booking_button(booking, desk.settings.timezone), Admin(action="booking", id=booking.id))
        for booking in bookings
    ]
    is_off = day in await desk.db.days_off(day)
    back: Button = (texts.BTN_BACK, Admin(action="days"))
    await show(callback, Screen(texts.day_title(day, bookings, is_off=is_off), keyboard(*buttons, back)))


async def on_booking(callback: CallbackQuery, callback_data: Admin, desk: Desk, bot: Bot) -> None:
    """Card of a booking, the question before cancelling it, and the cancelling itself."""
    booking = await desk.db.booking(callback_data.id)
    if booking is None:
        await show(callback, home_screen())
        return
    may_change = desk.may_change(booking, by_admin=True)
    match callback_data.action:
        case "cancel" if may_change:
            yes: Button = (texts.BTN_CANCEL_YES, Admin(action="cancel_yes", id=booking.id))
            no: Button = (texts.BTN_CANCEL_NO, Admin(action="booking", id=booking.id))
            screen = Screen(texts.ask_cancel(booking, desk.settings, for_admin=True), keyboard(yes, no))
        case "cancel_yes" if booking.active:
            screen = await _cancel(desk, bot, booking)
        case _:
            screen = _booking_screen(desk, booking, may_change=may_change)
    await show(callback, screen)


async def _cancel(desk: Desk, bot: Bot, booking: Booking) -> Screen:
    back = keyboard(_back_to_day(desk, booking))
    try:
        await desk.cancel(booking, by_admin=True)
    except TooLate:
        return Screen(texts.ADMIN_TOO_LATE, back)
    text = texts.CANCELLED
    if booking.client.tg_id is not None:
        news = Screen(
            texts.client_cancelled_by_admin(booking, desk.settings),
            keyboard((texts.BTN_BOOK, Menu(to="services"))),
        )
        if not await notify(bot, booking.client.tg_id, news):
            text += texts.CLIENT_NOT_REACHED
    return Screen(text, back)


def _booking_screen(desk: Desk, booking: Booking, *, may_change: bool) -> Screen:
    buttons: list[Button] = []
    if may_change:
        buttons = [
            (texts.BTN_MOVE, AdminPick(step=Step.DAYS, booking_id=booking.id)),
            (texts.BTN_CANCEL, Admin(action="cancel", id=booking.id)),
        ]
    text = texts.booking_card(booking, desk.settings, for_admin=True)
    return Screen(text, keyboard(*buttons, _back_to_day(desk, booking)))


def _back_to_day(desk: Desk, booking: Booking) -> Button:
    day = booking.starts_at.astimezone(desk.settings.timezone).date()
    return texts.day_label(day), Admin(action="day", id=day.toordinal())


# Services


async def on_services(callback: CallbackQuery, desk: Desk) -> None:
    services = await desk.db.services(only_active=False)
    buttons = [
        (
            ("" if service.active else "(скрыта) ") + texts.service_line(service, desk.settings),
            Admin(action="service", id=service.id),
        )
        for service in services
    ]
    add: Button = (texts.BTN_ADD_SERVICE, Admin(action="service_add"))
    await show(callback, Screen(texts.SERVICES, keyboard(*buttons, footer=[add, HOME])))


def _service_screen(desk: Desk, service: Service) -> Screen:
    toggle = texts.BTN_HIDE if service.active else texts.BTN_SHOW
    return Screen(
        texts.service_card(service, desk.settings),
        keyboard(
            (texts.BTN_NAME, Admin(action="service_name", id=service.id)),
            (texts.BTN_MINUTES, Admin(action="service_minutes", id=service.id)),
            (texts.BTN_PRICE, Admin(action="service_price", id=service.id)),
            (toggle, Admin(action="service_toggle", id=service.id)),
            (texts.BTN_BACK, Admin(action="services")),
        ),
    )


async def on_service(callback: CallbackQuery, callback_data: Admin, state: FSMContext, desk: Desk) -> None:
    service = await desk.db.service(callback_data.id)
    if service is None:
        await on_services(callback, desk)
        return
    forms = {
        "service_name": (ServiceForm.name, texts.ASK_SERVICE_NAME),
        "service_minutes": (ServiceForm.minutes, texts.ASK_SERVICE_MINUTES),
        "service_price": (ServiceForm.price, texts.ASK_SERVICE_PRICE),
    }
    if callback_data.action in forms:
        form, question = forms[callback_data.action]
        await state.set_data({"service_id": service.id})
        await state.set_state(form)
        back: Button = (texts.BTN_BACK, Admin(action="service", id=service.id))
        await show(callback, Screen(question, keyboard(back)))
        return
    if callback_data.action == "service_toggle":
        await desk.db.update_service(service.id, active=not service.active)
        service = await desk.db.service(service.id) or service
    await show(callback, _service_screen(desk, service))


async def on_service_add(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_data({})
    await state.set_state(ServiceForm.name)
    await show(callback, Screen(texts.ASK_SERVICE_NAME, keyboard((texts.BTN_BACK, Admin(action="services")))))


async def on_service_name(message: Message, state: FSMContext, desk: Desk) -> None:
    name = " ".join((message.text or "").split())
    if not 1 <= len(name) <= 40:
        await message.answer(texts.BAD_VALUE + texts.ASK_SERVICE_NAME)
        return
    service_id = (await state.get_data()).get("service_id")
    if service_id:
        await desk.db.update_service(service_id, name=name)
        await _show_saved(message, state, desk, service_id)
        return
    await state.update_data(name=name)
    await state.set_state(ServiceForm.minutes)
    await message.answer(texts.ASK_SERVICE_MINUTES)


async def on_service_minutes(message: Message, state: FSMContext, desk: Desk) -> None:
    minutes = _number(message.text, low=5, high=720)
    if minutes is None:
        await message.answer(texts.BAD_VALUE + texts.ASK_SERVICE_MINUTES)
        return
    service_id = (await state.get_data()).get("service_id")
    if service_id:
        await desk.db.update_service(service_id, minutes=minutes)
        await _show_saved(message, state, desk, service_id)
        return
    await state.update_data(minutes=minutes)
    await state.set_state(ServiceForm.price)
    await message.answer(texts.ASK_SERVICE_PRICE)


async def on_service_price(message: Message, state: FSMContext, desk: Desk) -> None:
    price = _number(message.text, low=0, high=9_999_999)
    if price is None:
        await message.answer(texts.BAD_VALUE + texts.ASK_SERVICE_PRICE)
        return
    data = await state.get_data()
    service_id = data.get("service_id")
    if service_id:
        await desk.db.update_service(service_id, price=price)
    else:
        service_id = await desk.db.add_service(data["name"], data["minutes"], price)
    await _show_saved(message, state, desk, service_id)


async def _show_saved(message: Message, state: FSMContext, desk: Desk, service_id: int) -> None:
    await state.clear()
    service = await desk.db.service(service_id)
    assert service is not None  # services are hidden, never deleted
    await show(message, _service_screen(desk, service))


def _number(text: str | None, *, low: int, high: int) -> int | None:
    digits = "".join((text or "").split())
    if not (digits.isascii() and digits.isdecimal() and len(digits) < 10):
        return None
    return int(digits) if low <= int(digits) <= high else None


# Working hours


async def _hours_screen(desk: Desk, note: str = "") -> Screen:
    hours = await desk.db.work_hours()
    buttons = [
        (texts.hours_button(weekday, intervals), Admin(action="hours_day", id=weekday))
        for weekday, intervals in hours.items()
    ]
    return Screen(texts.HOURS + note, keyboard(*buttons, footer=[HOME]))


async def on_hours(callback: CallbackQuery, desk: Desk) -> None:
    await show(callback, await _hours_screen(desk))


async def on_hours_day(callback: CallbackQuery, callback_data: Admin, state: FSMContext, desk: Desk) -> None:
    weekday = callback_data.id
    await state.set_data({"weekday": weekday})
    await state.set_state(HoursForm.hours)
    buttons = keyboard(
        (texts.BTN_CLOSED, Admin(action="hours_closed", id=weekday)),
        (texts.BTN_BACK, Admin(action="hours")),
    )
    hours = await desk.db.work_hours()
    await show(callback, Screen(texts.ask_hours(weekday, hours[weekday]), buttons))


async def on_hours_closed(callback: CallbackQuery, callback_data: Admin, desk: Desk) -> None:
    await desk.db.set_work_hours(callback_data.id, [])
    await show(callback, await _hours_screen(desk, texts.KEPT_BOOKINGS))


async def on_hours_text(message: Message, state: FSMContext, desk: Desk) -> None:
    try:
        intervals = parse_intervals(message.text or "")
    except ValueError:
        await message.answer(texts.BAD_HOURS)
        return
    await desk.db.set_work_hours((await state.get_data())["weekday"], intervals)
    await state.clear()
    await show(message, await _hours_screen(desk, texts.KEPT_BOOKINGS))


# Days off


async def _days_off_screen(desk: Desk, note: str = "") -> Screen:
    days = await desk.db.days_off(desk.today())
    shown = days[:90]  # Telegram allows 100 buttons
    buttons = [(texts.day_label(day), Admin(action="days_off_remove", id=day.toordinal())) for day in shown]
    add: Button = (texts.BTN_ADD_DAYS_OFF, Admin(action="days_off_add"))
    text = texts.DAYS_OFF if days else texts.NO_DAYS_OFF
    return Screen(text + note, keyboard(*buttons, width=2, footer=[add, HOME]))


async def on_days_off(callback: CallbackQuery, desk: Desk) -> None:
    await show(callback, await _days_off_screen(desk))


async def on_days_off_remove(callback: CallbackQuery, callback_data: Admin, desk: Desk) -> None:
    await desk.db.remove_day_off(date.fromordinal(callback_data.id))
    await show(callback, await _days_off_screen(desk))


async def on_days_off_add(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(DaysOffForm.dates)
    await show(callback, Screen(texts.ASK_DAYS_OFF, keyboard((texts.BTN_BACK, Admin(action="days_off")))))


async def on_days_off_text(message: Message, state: FSMContext, desk: Desk) -> None:
    try:
        first, last = parse_dates(message.text or "", desk.today())
    except ValueError:
        await message.answer(texts.BAD_DAYS_OFF)
        return
    await desk.db.add_days_off(first, last)
    await state.clear()
    timezone = desk.settings.timezone
    affected = await desk.db.bookings_between(day_bounds(first, timezone)[0], day_bounds(last, timezone)[1])
    await show(message, await _days_off_screen(desk, texts.KEPT_BOOKINGS if affected else ""))


def build_router() -> Router:
    router = Router(name="admin")
    router.message.filter(IsAdmin())
    router.callback_query.filter(IsAdmin())

    router.message.register(on_admin, Command("admin"))
    router.message.register(picking.on_name, AdminContactForm.name)
    router.message.register(picking.on_phone, AdminContactForm.phone)
    router.message.register(on_service_name, ServiceForm.name)
    router.message.register(on_service_minutes, ServiceForm.minutes)
    router.message.register(on_service_price, ServiceForm.price)
    router.message.register(on_hours_text, HoursForm.hours)
    router.message.register(on_days_off_text, DaysOffForm.dates)

    router.callback_query.register(picking.on_pick, AdminPick.filter())
    for actions, handler in (
        (("home",), on_home),
        (("new",), on_new),
        (("days",), on_days),
        (("day",), on_day),
        (("booking", "cancel", "cancel_yes"), on_booking),
        (("services",), on_services),
        (("service_add",), on_service_add),
        (("service", "service_name", "service_minutes", "service_price", "service_toggle"), on_service),
        (("hours",), on_hours),
        (("hours_day",), on_hours_day),
        (("hours_closed",), on_hours_closed),
        (("days_off",), on_days_off),
        (("days_off_add",), on_days_off_add),
        (("days_off_remove",), on_days_off_remove),
    ):
        router.callback_query.register(handler, Admin.filter(F.action.in_(actions)))
    return router
