"""The bot as a client sees it: only texts and buttons."""

from datetime import datetime

import pytest
from aiogram.exceptions import TelegramForbiddenError

from bot.callbacks import Mine, Pick, Step
from bot.db import Database, Service
from bot.desk import Desk
from bot.handlers.picking import parse_phone
from tests.clock import Clock
from tests.conftest import MOSCOW
from tests.telegram import FakeSession, Person


async def book(person: Person, day: str = "12 января", time: str = "12:00", name: str = "Анна") -> None:
    """The whole path of a new client."""
    await person.send("/start")
    await person.press("Записаться", "Стрижка, 60 мин", day, time)
    if "Как вас зовут" in person.text:
        await person.send(name)
        await person.share_phone("79000000001")
    await person.press("Подтвердить")


async def test_first_booking(anna: Person, admin: Person) -> None:
    await anna.send("/start")
    assert "Демо-салон" in anna.text
    assert "Управление" not in anna.buttons
    await anna.press("Записаться", "Стрижка, 60 мин, 1 500 ₽", "вт, 12 января", "12:00")
    assert anna.text == "Как вас зовут?"
    await anna.send("  Анна   <b>Петрова</b> ")
    await anna.share_phone("79000000001")
    assert "Проверьте запись" in anna.text
    assert "вт, 12 января, 12:00" in anna.text
    assert "Анна &lt;b&gt;Петрова&lt;/b&gt;, +79000000001" in anna.text
    await anna.press("Подтвердить")
    assert "Вы записаны" in anna.text

    assert "Новая запись" in admin.text
    assert "+79000000001" in admin.text
    await admin.press("Открыть запись")
    assert "Перенести" in admin.buttons


async def test_contacts_are_asked_once_and_can_be_corrected(anna: Person) -> None:
    await book(anna)
    await anna.press("В меню", "Записаться", "Консультация", "13 января", "15:00")
    assert "Анна, +79000000001" in anna.text
    await anna.press("Изменить имя и телефон")
    await anna.send("Аня")
    await anna.send("8 (900) 000-00-02")
    assert "Аня, +79000000002" in anna.text
    await anna.press("Подтвердить")
    assert "Вы записаны" in anna.text


async def test_wrong_name_and_phone_are_asked_again(anna: Person) -> None:
    await anna.send("/start")
    await anna.press("Записаться", "Стрижка, 60", "12 января", "12:00")
    await anna.send(sticker=None)
    assert "Напишите имя текстом" in anna.text
    await anna.send("х" * 61)
    assert "Напишите имя текстом" in anna.text
    await anna.send("Анна")
    await anna.send("потом скажу")
    assert "Не похоже на номер" in anna.text
    await anna.send("9000000001")
    assert "Проверьте запись" in anna.text


async def test_slot_taken_while_the_client_was_typing(anna: Person, boris: Person) -> None:
    for person in (anna, boris):
        await person.send("/start")
        await person.press("Записаться", "Стрижка, 60", "12 января", "12:00")
        await person.send("Имя")
        await person.share_phone(f"7900000000{person.id % 10}")
    await anna.press("Подтвердить")
    await boris.press("Подтвердить")
    assert "Вы записаны" in anna.text
    assert "уже заняли" in boris.text
    assert "11:00" in boris.buttons
    assert not {"11:30", "12:00", "12:30"} & set(boris.buttons)
    await boris.press("13:00", "Подтвердить")
    assert "Вы записаны" in boris.text


async def test_double_press_books_once(anna: Person, admin: Person) -> None:
    await anna.send("/start")
    await anna.press("Записаться", "Стрижка, 60", "12 января", "12:00")
    await anna.send("Анна")
    await anna.share_phone("79000000001")
    confirm = anna.button("Подтвердить")
    await anna.press_data(confirm)
    await anna.press_data(confirm)
    assert "Вы записаны" in anna.text
    assert len(admin.chat) == 1


async def test_move(anna: Person, admin: Person) -> None:
    await book(anna)
    await anna.press("Перенести или отменить", "Перенести")
    await anna.press("12 января")
    assert "12:00" not in anna.buttons
    assert "12:30" in anna.buttons
    await anna.press("Назад", "14 января", "10:00")
    assert "Было: вт, 12 января, 12:00" in anna.text
    await anna.press("Подтвердить")
    assert "Запись перенесена" in anna.text
    assert "чт, 14 января, 10:00" in anna.text
    assert "Клиент перенёс запись" in admin.text
    assert "Было: вт, 12 января, 12:00" in admin.text


async def test_cancel(anna: Person, admin: Person) -> None:
    await book(anna)
    await anna.send("/my")
    await anna.press("12 января", "Отменить запись", "Нет, оставить", "Отменить запись")
    yes = anna.button("Да, отменить")
    await anna.press_data(yes)
    assert anna.text == "Запись отменена."
    assert "Клиент отменил запись" in admin.text
    told = len(admin.chat)
    await anna.press_data(yes)
    assert len(admin.chat) == told
    await anna.send("/my")
    assert "нет предстоящих записей" in anna.text


async def test_too_late_to_change(anna: Person, clock: Clock) -> None:
    await book(anna)
    await anna.press("Перенести или отменить")
    move, cancel = anna.button("Перенести"), anna.button("Отменить запись")
    clock.now = datetime(2027, 1, 12, 10, 30, tzinfo=MOSCOW)
    await anna.press_data(move)
    assert "уже нельзя изменить" in anna.text
    assert "+7 900 000-00-00" in anna.text
    await anna.press_data(cancel)
    assert "уже нельзя изменить" in anna.text
    assert "Да, отменить" not in anna.buttons


async def test_limit(anna: Person) -> None:
    await book(anna)
    for time in ("14:00", "16:00"):
        await anna.press("В меню", "Записаться", "Стрижка, 60", "12 января", time, "Подтвердить")
    await anna.press("В меню", "Записаться", "Стрижка, 60")
    assert "не больше 3" in anna.text


async def test_somebody_elses_booking_is_out_of_reach(anna: Person, boris: Person, desk: Desk) -> None:
    """A modified Telegram app can send any button data it likes."""
    await book(anna)
    [booking] = await desk.db.client_bookings(anna.id, desk.now())
    for data in (
        *(Mine(action=action, booking_id=booking.id) for action in ("view", "cancel", "cancel_yes")),
        *(
            Pick(step=step, booking_id=booking.id, start=int(booking.starts_at.timestamp()) + 3600)
            for step in Step
        ),
    ):
        await boris.press_data(data.pack())
        assert "Стрижка" not in boris.text
    assert await desk.db.booking(booking.id) == booking


async def test_old_buttons_after_the_service_has_changed(anna: Person, db: Database) -> None:
    await anna.send("/start")
    await anna.press("Записаться", "Стрижка, 60", "12 января")
    time = anna.button("12:00")
    await anna.press_data(time)
    await anna.send("Анна")
    await anna.share_phone("79000000001")
    confirm = anna.button("Подтвердить")
    service: Service = (await db.services(only_active=True))[0]

    await db.update_service(service.id, price=9000)
    await anna.press_data(confirm)
    assert "только что изменились" in anna.text
    assert "9 000 ₽" in " ".join(anna.buttons)

    await db.update_service(service.id, active=False)
    for data in (time, confirm):
        await anna.press_data(data)
        assert "только что изменились" in anna.text
        assert "Стрижка, 60" not in " ".join(anna.buttons)


async def test_old_buttons_after_the_day_is_over(anna: Person, clock: Clock) -> None:
    await anna.send("/start")
    await anna.press("Записаться", "Стрижка, 60")
    today = anna.button("11 января")
    clock.advance(days=1)
    await anna.press_data(today)
    assert "Выберите день" in anna.text
    assert "пн, 11 января" not in anna.buttons


async def test_service_hidden_while_the_client_was_typing(anna: Person, db: Database) -> None:
    await anna.send("/start")
    await anna.press("Записаться", "Стрижка, 60", "12 января", "12:00")
    await anna.send("Анна")
    await db.update_service(1, active=False)
    await anna.share_phone("79000000001")
    assert "только что изменились" in anna.text


async def test_message_too_old_to_edit(anna: Person, telegram: FakeSession) -> None:
    await anna.send("/start")
    telegram.cannot_edit = "message can't be edited"
    await anna.press("Адрес и телефон")
    assert len(anna.chat) == 2
    assert "пн: 10:00-19:00" in anna.text


async def test_same_button_twice_changes_nothing(anna: Person, telegram: FakeSession) -> None:
    await anna.send("/start")
    telegram.cannot_edit = "message is not modified: specified new message content is the same"
    await anna.press("Адрес и телефон")
    assert len(anna.chat) == 1


async def test_no_free_time_at_all(anna: Person, admin: Person, db: Database) -> None:
    for weekday in range(7):
        await db.set_work_hours(weekday, [])
    await anna.send("/start")
    await anna.press("Записаться", "Стрижка, 60")
    assert "свободного времени нет. Позвоните нам" in anna.text
    await admin.send("/admin")
    await admin.press("Записать клиента", "Стрижка, 60")
    assert admin.text.endswith("свободного времени нет.")
    await anna.press("Назад", "В меню", "Адрес и телефон")
    assert "вс: выходной" in anna.text


@pytest.mark.parametrize("data", ["", "x", "pick:zz:1", "mine:view:999", "old:1:2"])
async def test_nonsense_from_a_button(anna: Person, data: str) -> None:
    await anna.press_data(data)
    assert anna.buttons


async def test_failure_is_reported_politely(anna: Person) -> None:
    await anna.press_data(Pick(step=Step.TIMES, service_id=1, day=0).pack())  # there is no day 0
    assert "Что-то пошло не так" in anna.text


async def test_unknown_text_leads_to_the_menu(anna: Person) -> None:
    await anna.send("Здравствуйте, можно завтра в 12?")
    assert "Записаться" in anna.buttons
    await anna.send("/id")
    assert "101" in anna.text


async def test_command_interrupts_a_question(anna: Person, db: Database) -> None:
    await anna.send("/start")
    await anna.press("Записаться", "Стрижка, 60", "12 января", "12:00")
    await anna.send("/start")
    await anna.send("Анна")
    assert "Я понимаю только кнопки" in anna.text
    assert await db.client(anna.id) is None


async def test_bot_is_silent_in_groups(admin: Person, telegram: FakeSession) -> None:
    await admin.send("/admin", chat_type="group")
    await admin.send("/start", chat_type="supergroup")
    assert not telegram.calls


async def test_admin_who_blocked_the_bot_does_not_break_booking(
    anna: Person, admin: Person, telegram: FakeSession
) -> None:
    telegram.failures[admin.id] = TelegramForbiddenError
    await book(anna)
    assert "Вы записаны" in anna.text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("+7 900 123-45-67", "+79001234567"),
        ("8(900)1234567", "+79001234567"),
        ("9001234567", "+79001234567"),
        ("+420 601 123 456", "+420601123456"),
        ("+8613800138000", "+8613800138000"),
        ("123", None),
        ("позвоните 89001234567", None),
        ("+7 900 123-45-67-89-10-11", None),
        ("", None),
    ],
)
def test_phone_formats(text: str, expected: str | None) -> None:
    assert parse_phone(text) == expected
