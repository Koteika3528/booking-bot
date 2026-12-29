"""Small helpers for showing screens and sending messages."""

import logging
from collections.abc import Iterable
from contextlib import suppress
from typing import NamedTuple

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

log = logging.getLogger(__name__)

type Button = tuple[str, CallbackData]


class Screen(NamedTuple):
    text: str
    keyboard: InlineKeyboardMarkup | None = None


def keyboard(*buttons: Button, width: int = 1, footer: Iterable[Button] = ()) -> InlineKeyboardMarkup:
    """Buttons in rows of `width`, then footer buttons one per row."""
    rows = [buttons[i : i + width] for i in range(0, len(buttons), width)]
    rows += [(button,) for button in footer]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=text, callback_data=data.pack()) for text, data in row] for row in rows
        ]
    )


async def show(event: Message | CallbackQuery, screen: Screen) -> None:
    """Answer a message, or turn the message with the pressed button into the new screen."""
    if isinstance(event, Message):
        await event.answer(screen.text, reply_markup=screen.keyboard)
        return
    if isinstance(event.message, Message):
        try:
            await event.message.edit_text(screen.text, reply_markup=screen.keyboard)
            return
        except TelegramBadRequest as error:
            if "message is not modified" in error.message:
                return
            log.info("Cannot edit the message, sending a new one: %s", error.message)
    assert event.bot is not None  # always set for an update that came through the dispatcher
    await event.bot.send_message(event.from_user.id, screen.text, reply_markup=screen.keyboard)


async def drop_buttons(event: CallbackQuery) -> None:
    """Remove the buttons of a screen that is answered with a new message."""
    if isinstance(event.message, Message):
        with suppress(TelegramAPIError):
            await event.message.edit_reply_markup()


async def notify(bot: Bot, chat_id: int, screen: Screen) -> bool:
    """Write to somebody first. They may have blocked the bot, that must not break anything."""
    try:
        await bot.send_message(chat_id, screen.text, reply_markup=screen.keyboard)
    except TelegramAPIError as error:
        log.warning("Message to %s was not delivered: %s", chat_id, error)
        return False
    return True
