"""Service, day, time, summary: the steps shared by clients and the admin.

Which of them it is follows from the button class: AdminPick is only accepted by the admin router.
"""

import re
from datetime import date, datetime, timedelta

from aiogram import Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove

from bot import texts
from bot.callbacks import Admin, AdminPick, Menu, Mine, Pick, Step
from bot.db import Booking, Contact, Service
from bot.desk import AlreadyDone, Desk, ServiceChanged, SlotTaken, TooLate, TooManyBookings
from bot.ui import Button, Screen, drop_buttons, keyboard, notify, show

MAX_NAME = 60


class ClientForm(StatesGroup):
    name = State()
    phone = State()


class AdminContactForm(StatesGroup):
    name = State()
    phone = State()


async def services_screen(desk: Desk, kind: type[Pick], note: str = "") -> Screen:
    services = await desk.db.services(only_active=True)
    buttons = [
        (texts.service_line(service, desk.settings), kind(step=Step.DAYS, service_id=service.id))
        for service in services
    ]
    text = texts.CHOOSE_SERVICE if services else texts.NO_SERVICES
    return Screen(_with(note, text), keyboard(*buttons, footer=[_home(kind)]))


async def on_pick(
    callback: CallbackQuery, callback_data: Pick, state: FSMContext, desk: Desk, bot: Bot
) -> None:
    pick, kind = callback_data, type(callback_data)
    by_admin = isinstance(pick, AdminPick)
    settings = desk.settings
    try:
        subject = await _subject(desk, pick, callback.from_user.id)
        match pick.step:
            case Step.DAYS:
                if not by_admin and not pick.booking_id:
                    await desk.check_limit(callback.from_user.id)
                screen = await _days_screen(desk, pick, subject)
            case Step.TIMES:
                screen = await _times_screen(desk, pick, subject)
            case Step.SUMMARY | Step.CONTACT:
                contact = await _contact(desk, state, callback.from_user.id, by_admin=by_admin)
                if isinstance(subject, Service) and (contact is None or pick.step == Step.CONTACT):
                    await drop_buttons(callback)
                    await _ask_name(callback, pick, state, bot)
                    return
                screen = _summary_screen(desk, pick, subject, contact)
            case Step.DONE:
                contact = await _contact(desk, state, callback.from_user.id, by_admin=by_admin)
                screen = await _finish(desk, bot, pick, subject, contact)
                await state.clear()
    except AlreadyDone as done:
        screen = _done_screen(desk, done.booking, by_admin=by_admin, was_moved=bool(pick.booking_id))
    except SlotTaken:
        screen = await _times_screen(desk, pick, subject, texts.SLOT_TAKEN)
    except ServiceChanged:
        screen = await services_screen(desk, kind, texts.SERVICE_CHANGED)
    except TooManyBookings:
        my_bookings: Button = (texts.BTN_MY, Menu(to="bookings"))
        screen = Screen(texts.too_many(settings), keyboard(my_bookings, footer=[_home(kind)]))
    except TooLate:
        text = texts.ADMIN_TOO_LATE if by_admin else texts.too_late(settings)
        screen = Screen(text, keyboard(footer=[_home(kind)]))
    await show(callback, screen)


async def _subject(desk: Desk, pick: Pick, user_id: int) -> Service | Booking:
    """What the time is chosen for: a service to book or an existing booking to move."""
    if not pick.booking_id:
        service = await desk.db.service(pick.service_id)
        if service is None or not service.active:
            raise ServiceChanged
        return service
    by_admin = isinstance(pick, AdminPick)
    booking = await desk.db.booking(pick.booking_id)
    if booking is None or not (by_admin or booking.client.tg_id == user_id):
        raise TooLate
    if not desk.may_change(booking, by_admin=by_admin):
        raise TooLate
    return booking


async def _free_times(desk: Desk, pick: Pick, subject: Service | Booking) -> dict[date, list[datetime]]:
    by_admin = isinstance(pick, AdminPick)
    if isinstance(subject, Booking):
        return await desk.free_times(subject.length, by_admin=by_admin, moving=subject)
    return await desk.free_times(timedelta(minutes=subject.minutes), by_admin=by_admin)


async def _days_screen(desk: Desk, pick: Pick, subject: Service | Booking, note: str = "") -> Screen:
    kind = type(pick)
    free = await _free_times(desk, pick, subject)
    buttons = [
        (texts.day_label(day), pick.model_copy(update={"step": Step.TIMES, "day": day.toordinal()}))
        for day in free
    ]
    if isinstance(subject, Booking):
        title, back = subject.service_name, _card_button(texts.BTN_BACK, kind, subject)
    elif kind is AdminPick:
        title, back = subject.name, (texts.BTN_BACK, Admin(action="new"))
    else:
        title, back = subject.name, (texts.BTN_BACK, Menu(to="services"))
    text = texts.choose_day(title) if free else texts.no_free_time(desk.settings, for_admin=kind is AdminPick)
    return Screen(_with(note, text), keyboard(*buttons, width=2, footer=[back]))


async def _times_screen(desk: Desk, pick: Pick, subject: Service | Booking, note: str = "") -> Screen:
    slots = (await _free_times(desk, pick, subject)).get(pick.date)
    if not slots:
        return await _days_screen(desk, pick, subject, note or texts.SLOT_TAKEN)
    buttons = [
        (
            f"{slot.astimezone(desk.settings.timezone):%H:%M}",
            pick.model_copy(update={"step": Step.SUMMARY, "start": int(slot.timestamp())}),
        )
        for slot in slots
    ]
    title = subject.service_name if isinstance(subject, Booking) else subject.name
    back = (texts.BTN_BACK, pick.model_copy(update={"step": Step.DAYS}))
    text = _with(note, texts.choose_time(title, pick.date))
    return Screen(text, keyboard(*buttons, width=4, footer=[back]))


def _summary_screen(desk: Desk, pick: Pick, subject: Service | Booking, contact: Contact | None) -> Screen:
    done = pick.model_copy(update={"step": Step.DONE})
    footer = [(texts.BTN_OTHER_TIME, pick.model_copy(update={"step": Step.TIMES}))]
    if isinstance(subject, Booking):
        text = texts.move_summary(subject, pick.moment, desk.settings)
    else:
        assert contact is not None
        done = done.model_copy(update={"minutes": subject.minutes, "price": subject.price})
        text = texts.summary(subject, pick.moment, contact, desk.settings)
        footer.append((texts.BTN_OTHER_CONTACT, pick.model_copy(update={"step": Step.CONTACT})))
    return Screen(text, keyboard((texts.BTN_CONFIRM, done), footer=[*footer, _home(type(pick))]))


async def _finish(
    desk: Desk, bot: Bot, pick: Pick, subject: Service | Booking, contact: Contact | None
) -> Screen:
    by_admin = isinstance(pick, AdminPick)
    settings = desk.settings
    if isinstance(subject, Booking):
        booking = await desk.move(subject, pick.moment, by_admin=by_admin)
        screen = _done_screen(desk, booking, by_admin=by_admin, was_moved=True)
        if not by_admin:
            await notify_admins(desk, bot, booking, texts.admin_moved(booking, subject.starts_at, settings))
        elif booking.client.tg_id is not None:
            text = texts.client_moved_by_admin(booking, subject.starts_at, settings)
            if not await notify(
                bot, booking.client.tg_id, Screen(text, keyboard(change_button(booking, Pick)))
            ):
                screen = screen._replace(text=screen.text + texts.CLIENT_NOT_REACHED)
        return screen

    if contact is None or (pick.minutes, pick.price) != (subject.minutes, subject.price):
        raise ServiceChanged
    booking = await desk.book(subject, pick.moment, contact, by_admin=by_admin)
    if not by_admin:
        await notify_admins(desk, bot, booking, texts.admin_booked(booking, settings))
    return _done_screen(desk, booking, by_admin=by_admin, was_moved=False)


def _done_screen(desk: Desk, booking: Booking, *, by_admin: bool, was_moved: bool) -> Screen:
    text = (texts.moved if was_moved else texts.booked)(booking, desk.settings, for_admin=by_admin)
    kind = AdminPick if by_admin else Pick
    return Screen(text, keyboard(change_button(booking, kind), footer=[_home(kind)]))


async def notify_admins(desk: Desk, bot: Bot, booking: Booking, text: str) -> None:
    open_card = keyboard(_card_button(texts.BTN_ADMIN_OPEN, AdminPick, booking))
    for admin_id in desk.settings.admin_ids:
        await notify(bot, admin_id, Screen(text, open_card if booking.active else None))


def change_button(booking: Booking, kind: type[Pick]) -> Button:
    return _card_button(texts.BTN_CHANGE, kind, booking)


# Name and phone


async def _contact(desk: Desk, state: FSMContext, user_id: int, *, by_admin: bool) -> Contact | None:
    if not by_admin:
        return await desk.db.client(user_id)
    data = await state.get_data()
    return Contact(data["name"], data["phone"]) if "phone" in data else None


async def _ask_name(callback: CallbackQuery, pick: Pick, state: FSMContext, bot: Bot) -> None:
    by_admin = isinstance(pick, AdminPick)
    await state.set_data({"pick": pick.pack()})
    await state.set_state(AdminContactForm.name if by_admin else ClientForm.name)
    await bot.send_message(callback.from_user.id, texts.ADMIN_ASK_NAME if by_admin else texts.ASK_NAME)


async def on_name(message: Message, state: FSMContext) -> None:
    name = " ".join((message.text or "").split())
    if not name or name.startswith("/") or len(name) > MAX_NAME:
        await message.answer(texts.BAD_NAME)
        return
    await state.update_data(name=name)
    if await state.get_state() == AdminContactForm.name.state:
        await state.set_state(AdminContactForm.phone)
        await message.answer(texts.ADMIN_ASK_PHONE)
        return
    await state.set_state(ClientForm.phone)
    button = KeyboardButton(text=texts.BTN_SEND_PHONE, request_contact=True)
    markup = ReplyKeyboardMarkup(keyboard=[[button]], resize_keyboard=True, one_time_keyboard=True)
    await message.answer(texts.ASK_PHONE, reply_markup=markup)


async def on_phone(message: Message, state: FSMContext, desk: Desk) -> None:
    assert message.from_user is not None  # only private chats get here
    by_admin = await state.get_state() == AdminContactForm.phone.state
    phone = parse_phone(message.contact.phone_number if message.contact else message.text or "")
    if by_admin and message.text and message.text.strip() in "-–—":
        phone = ""
    if phone is None:
        await message.answer(texts.BAD_PHONE)
        return
    data = await state.get_data()
    if by_admin:
        await state.update_data(phone=phone)
        contact = Contact(data["name"], phone)
        pick: Pick = AdminPick.unpack(data["pick"])
    else:
        contact = Contact(data["name"], phone, message.from_user.id)
        pick = Pick.unpack(data["pick"])
        await desk.db.save_client(contact)
        await state.clear()
    await state.set_state(None)
    await message.answer(texts.THANKS, reply_markup=ReplyKeyboardRemove())
    try:
        subject = await _subject(desk, pick, message.from_user.id)
        screen = _summary_screen(desk, pick, subject, contact)
    except ServiceChanged:
        screen = await services_screen(desk, type(pick), texts.SERVICE_CHANGED)
    await show(message, screen)


def parse_phone(text: str) -> str | None:
    """Digits with a plus. A Russian number may be typed with 8 or without the country code."""
    if not re.fullmatch(r"\+?[\d\s()\-.]+", text.strip()):
        return None
    digits = re.sub(r"\D", "", text)
    if not text.strip().startswith("+"):
        if len(digits) == 11 and digits[0] == "8":
            digits = "7" + digits[1:]
        elif len(digits) == 10 and digits[0] == "9":
            digits = "7" + digits
    return f"+{digits}" if 10 <= len(digits) <= 15 else None


def _card_button(text: str, kind: type[Pick], booking: Booking) -> Button:
    if kind is AdminPick:
        return text, Admin(action="booking", id=booking.id)
    return text, Mine(action="view", booking_id=booking.id)


def _home(kind: type[Pick]) -> Button:
    return texts.BTN_HOME, Admin(action="home") if kind is AdminPick else Menu(to="home")


def _with(note: str, text: str) -> str:
    return f"{note}\n\n{text}" if note else text
