"""A pretend Telegram: the bot runs for real, only the network is replaced."""

from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from itertools import count
from typing import Any

from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.methods import AnswerCallbackQuery, EditMessageReplyMarkup, EditMessageText, SendMessage
from aiogram.methods.base import TelegramMethod
from aiogram.types import CallbackQuery, Chat, Contact, InlineKeyboardMarkup, Message, Update, User

from tests.clock import Clock

_ids = count(1)


@dataclass
class Shown:
    """A message as the person sees it now."""

    id: int
    text: str
    buttons: dict[str, str] = field(default_factory=dict)


class FakeSession(BaseSession):
    """Keeps every chat in memory and answers like the Bot API."""

    def __init__(self, clock: Clock) -> None:
        super().__init__()
        self.clock = clock
        self.chats: dict[int, list[Shown]] = {}
        self.calls: list[TelegramMethod[Any]] = []
        self.failures: dict[int, type[TelegramAPIError]] = {}
        """Chats where sending ends with this error."""
        self.cannot_edit = ""
        """The reason why messages cannot be edited, if so."""

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,  # noqa: ASYNC109 - the signature is aiogram's
    ) -> Any:
        self.calls.append(method)
        call: TelegramMethod[Any] = method
        if isinstance(method, SendMessage):
            chat_id = int(method.chat_id or 0)
            if chat_id in self.failures:
                raise self.failures[chat_id](method=call, message="this chat fails on purpose")
            assert 0 < len(method.text) <= 4096
            shown = Shown(next(_ids), method.text, _buttons(method.reply_markup))
            self.chats.setdefault(chat_id, []).append(shown)
            return self.message(chat_id, shown)
        if isinstance(method, EditMessageText | EditMessageReplyMarkup):
            if self.cannot_edit:
                raise TelegramBadRequest(method=call, message=f"Bad Request: {self.cannot_edit}")
            chat_id = int(method.chat_id or 0)
            shown = next(message for message in self.chats[chat_id] if message.id == method.message_id)
            if isinstance(method, EditMessageText):
                shown.text = method.text or ""
            shown.buttons = _buttons(method.reply_markup)
            return self.message(chat_id, shown)
        return True

    def message(self, chat_id: int, shown: Shown) -> Message:
        chat = Chat(id=chat_id, type="private")
        return Message(message_id=shown.id, date=self.clock.now, chat=chat, text=shown.text)

    async def close(self) -> None:
        pass

    async def stream_content(self, *args: Any, **kwargs: Any) -> AsyncGenerator[bytes, None]:
        raise NotImplementedError
        yield b""


def _buttons(markup: Any) -> dict[str, str]:
    if not isinstance(markup, InlineKeyboardMarkup):
        return {}
    buttons = [button for row in markup.inline_keyboard for button in row]
    assert len(buttons) <= 100, "Telegram refuses more than 100 buttons"
    assert all(1 <= len((button.callback_data or "").encode()) <= 64 for button in buttons)
    return {button.text: button.callback_data or "" for button in buttons}


class Person:
    """Somebody with a phone in their hands."""

    def __init__(self, bot: Bot, session: FakeSession, dispatcher: Dispatcher, user_id: int) -> None:
        self.bot, self.session, self.dispatcher, self.id = bot, session, dispatcher, user_id
        self.user = User(id=user_id, is_bot=False, first_name="Someone")

    @property
    def chat(self) -> list[Shown]:
        return self.session.chats.setdefault(self.id, [])

    @property
    def text(self) -> str:
        return self.chat[-1].text

    @property
    def buttons(self) -> dict[str, str]:
        return self.chat[-1].buttons

    def button(self, label: str) -> str:
        found = [data for text, data in self.buttons.items() if label in text]
        assert found, f"no button {label!r} among {list(self.buttons)} under {self.text!r}"
        return found[0]

    async def send(self, text: str | None = None, *, chat_type: str = "private", **content: Any) -> None:
        chat = Chat(id=self.id, type=chat_type)
        message = Message(
            message_id=next(_ids),
            date=self.session.clock.now,
            chat=chat,
            from_user=self.user,
            text=text,
            **content,
        )
        await self.dispatcher.feed_update(self.bot, Update(update_id=next(_ids), message=message))

    async def share_phone(self, phone: str) -> None:
        await self.send(contact=Contact(phone_number=phone, first_name="Someone", user_id=self.id))

    async def press(self, *labels: str) -> None:
        for label in labels:
            await self.press_data(self.button(label))

    async def press_data(self, data: str) -> None:
        """Press a button by its data: an old one, or one that was never shown to this person."""
        if not self.chat:
            self.chat.append(Shown(next(_ids), "an old message"))
        query = CallbackQuery(
            id=str(next(_ids)),
            from_user=self.user,
            chat_instance="1",
            message=self.session.message(self.id, self.chat[-1]),
            data=data,
        )
        answers = self._answers()
        await self.dispatcher.feed_update(self.bot, Update(update_id=next(_ids), callback_query=query))
        assert self._answers() == answers + 1, "the button was left loading"

    def _answers(self) -> int:
        return sum(isinstance(call, AnswerCallbackQuery) for call in self.session.calls)
