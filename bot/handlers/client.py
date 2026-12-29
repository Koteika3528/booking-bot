"""What every user can do."""

from aiogram import Bot, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot import texts
from bot.callbacks import Admin, Menu, Mine, Pick, Step
from bot.db import Booking
from bot.desk import Desk, TooLate
from bot.handlers import picking
from bot.handlers.picking import ClientForm
from bot.ui import Button, Screen, keyboard, show

HOME: Button = (texts.BTN_HOME, Menu(to="home"))


def home_screen(desk: Desk, user_id: int, text: str = "") -> Screen:
    buttons: list[Button] = [
        (texts.BTN_BOOK, Menu(to="services")),
        (texts.BTN_MY, Menu(to="bookings")),
        (texts.BTN_CONTACTS, Menu(to="contacts")),
    ]
    if user_id in desk.settings.admin_ids:
        buttons.append((texts.BTN_ADMIN, Admin(action="home")))
    return Screen(text or texts.welcome(desk.settings), keyboard(*buttons))


async def bookings_screen(desk: Desk, user_id: int) -> Screen:
    bookings = await desk.db.client_bookings(user_id, desk.now())
    buttons = [
        (
            f"{texts.when(booking.starts_at, desk.settings.timezone)}, {booking.service_name}",
            Mine(action="view", booking_id=booking.id),
        )
        for booking in bookings
    ]
    text = texts.MY_BOOKINGS if bookings else texts.NO_BOOKINGS
    book: Button = (texts.BTN_BOOK, Menu(to="services"))
    return Screen(text, keyboard(*buttons, footer=[HOME] if bookings else [book, HOME]))


async def on_start(message: Message, state: FSMContext, desk: Desk) -> None:
    await state.clear()
    await show(message, home_screen(desk, message.chat.id))


async def on_my(message: Message, state: FSMContext, desk: Desk) -> None:
    await state.clear()
    await show(message, await bookings_screen(desk, message.chat.id))


async def on_id(message: Message) -> None:
    await message.answer(texts.your_id(message.chat.id))


async def on_menu(callback: CallbackQuery, callback_data: Menu, desk: Desk) -> None:
    match callback_data.to:
        case "services":
            screen = await picking.services_screen(desk, Pick)
        case "bookings":
            screen = await bookings_screen(desk, callback.from_user.id)
        case "contacts":
            text = texts.contacts(desk.settings, await desk.db.work_hours())
            screen = Screen(text, keyboard(HOME))
        case _:
            screen = home_screen(desk, callback.from_user.id)
    await show(callback, screen)


async def on_mine(callback: CallbackQuery, callback_data: Mine, desk: Desk, bot: Bot) -> None:
    booking = await desk.db.booking(callback_data.booking_id)
    if booking is None or booking.client.tg_id != callback.from_user.id:
        await show(callback, await bookings_screen(desk, callback.from_user.id))
        return
    match callback_data.action:
        case "cancel" if desk.may_change(booking, by_admin=False):
            yes: Button = (texts.BTN_CANCEL_YES, Mine(action="cancel_yes", booking_id=booking.id))
            no: Button = (texts.BTN_CANCEL_NO, Mine(action="view", booking_id=booking.id))
            screen = Screen(texts.ask_cancel(booking, desk.settings), keyboard(yes, no))
        case "cancel_yes" if booking.active:
            screen = await _cancel(desk, bot, booking)
        case _:
            screen = _booking_screen(desk, booking)
    await show(callback, screen)


async def _cancel(desk: Desk, bot: Bot, booking: Booking) -> Screen:
    try:
        await desk.cancel(booking, by_admin=False)
    except TooLate:
        return Screen(texts.too_late(desk.settings), keyboard(HOME))
    await picking.notify_admins(desk, bot, booking, texts.admin_cancelled(booking, desk.settings))
    return Screen(texts.CANCELLED, keyboard((texts.BTN_BOOK, Menu(to="services")), HOME))


def _booking_screen(desk: Desk, booking: Booking) -> Screen:
    text = texts.booking_card(booking, desk.settings)
    buttons: list[Button] = []
    if desk.may_change(booking, by_admin=False):
        buttons = [
            (texts.BTN_MOVE, Pick(step=Step.DAYS, booking_id=booking.id)),
            (texts.BTN_CANCEL, Mine(action="cancel", booking_id=booking.id)),
        ]
    elif booking.active:
        text += f"\n\n{texts.too_late(desk.settings)}"
    return Screen(text, keyboard(*buttons, (texts.BTN_BACK, Menu(to="bookings"))))


async def on_unknown_message(message: Message, desk: Desk) -> None:
    await show(message, home_screen(desk, message.chat.id, texts.NOT_UNDERSTOOD))


async def on_unknown_button(callback: CallbackQuery, desk: Desk) -> None:
    await show(callback, home_screen(desk, callback.from_user.id, texts.OUTDATED))


def build_commands_router() -> Router:
    """Goes before all the others, so a command is never taken for an answer to a question."""
    router = Router(name="commands")
    router.message.register(on_start, CommandStart())
    router.message.register(on_my, Command("my"))
    router.message.register(on_id, Command("id"))
    return router


def build_router() -> Router:
    router = Router(name="client")
    router.message.register(picking.on_name, ClientForm.name)
    router.message.register(picking.on_phone, ClientForm.phone)
    router.callback_query.register(on_menu, Menu.filter())
    router.callback_query.register(on_mine, Mine.filter())
    router.callback_query.register(picking.on_pick, Pick.filter())
    # Anything else: stickers, random text, buttons of older versions.
    router.message.register(on_unknown_message)
    router.callback_query.register(on_unknown_button)
    return router
