"""Puts the parts together."""

import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ChatType, ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import SimpleEventIsolation
from aiogram.types import BotCommand, BotCommandScopeChat, CallbackQuery, ErrorEvent, TelegramObject

from bot import texts
from bot.config import Settings
from bot.desk import Desk
from bot.handlers import admin, client

log = logging.getLogger(__name__)


def build_bot(settings: Settings) -> Bot:
    session = AiohttpSession(api=TelegramAPIServer.from_base(settings.api_url)) if settings.api_url else None
    return Bot(settings.token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))


def build_dispatcher(desk: Desk) -> Dispatcher:
    # Isolation: updates of one user are handled one by one, different users do not wait.
    dispatcher = Dispatcher(desk=desk, events_isolation=SimpleEventIsolation())
    # In a group everybody would see the clients' phones, so the bot only talks in private.
    dispatcher.message.filter(F.chat.type == ChatType.PRIVATE)
    dispatcher.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)
    dispatcher.callback_query.middleware(_finish_button_press)
    dispatcher.errors.register(_on_error)
    dispatcher.include_routers(client.build_commands_router(), admin.build_router(), client.build_router())
    return dispatcher


async def set_commands(bot: Bot, settings: Settings) -> None:
    """Fill the menu next to the input field. Nice to have, so failures are not fatal."""
    commands = [BotCommand(command=name, description=text) for name, text in texts.COMMANDS.items()]
    extra = [BotCommand(command=name, description=text) for name, text in texts.ADMIN_COMMANDS.items()]
    with suppress(TelegramAPIError):
        await bot.set_my_commands(commands)
    for admin_id in settings.admin_ids:
        with suppress(TelegramAPIError):  # an admin who has not opened the bot yet
            await bot.set_my_commands(extra + commands, scope=BotCommandScopeChat(chat_id=admin_id))


async def _finish_button_press(
    handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
    event: TelegramObject,
    data: dict[str, Any],
) -> Any:
    """Any button cancels a pending question; the loading mark on the button always goes away."""
    assert isinstance(event, CallbackQuery)
    state: FSMContext = data["state"]
    await state.set_state(None)
    try:
        return await handler(event, data)
    finally:
        with suppress(TelegramAPIError):  # Telegram refuses to answer presses that are too old
            await event.answer()


async def _on_error(event: ErrorEvent, bot: Bot) -> None:
    log.error("Update %s failed", event.update.update_id, exc_info=event.exception)
    source = event.update.message or event.update.callback_query
    if source and source.from_user:
        with suppress(TelegramAPIError):
            await bot.send_message(source.from_user.id, texts.FAILED)
