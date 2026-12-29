"""The admin section inside the bot."""

import re
from pathlib import Path

import pytest
from aiogram.exceptions import TelegramForbiddenError

from bot.callbacks import Admin, AdminPick, Step
from bot.db import Database
from bot.desk import Desk
from bot.handlers import admin as admin_handlers
from tests.telegram import FakeSession, Person
from tests.test_client import book


async def open_admin(admin: Person, *labels: str) -> None:
    await admin.send("/admin")
    await admin.press(*labels)


def all_actions() -> list[str]:
    """Every action mentioned in the code, so a new one cannot be forgotten here."""
    source = Path(admin_handlers.__file__).read_text(encoding="utf-8")
    return sorted(set(re.findall(r'Admin\(action="(\w+)"', source)))


async def test_strangers_get_nowhere(anna: Person, boris: Person, desk: Desk) -> None:
    await book(anna)
    [booking] = await desk.db.client_bookings(anna.id, desk.now())
    before = await _everything(desk)
    await boris.send("/admin")
    assert "Управление" not in boris.text
    actions = all_actions()
    assert len(actions) > 15
    forged = [Admin(action=action, id=booking.id).pack() for action in actions]
    forged += [
        AdminPick(
            step=step, booking_id=booking.id, day=booking.starts_at.toordinal(), start=1799748000
        ).pack()
        for step in Step
    ]
    for data in forged:
        await boris.press_data(data)
        assert "Эта кнопка устарела" in boris.text, data
        await boris.send("10:00-11:00")  # nor is a question of the admin section left open
        assert "Я понимаю только кнопки" in boris.text, data
    assert await _everything(desk) == before


async def _everything(desk: Desk) -> list[object]:
    db = desk.db
    return [
        await db.services(only_active=False),
        await db.work_hours(),
        await db.days_off(desk.today()),
        await db.client_bookings(101, desk.now()),
    ]


async def test_book_a_client_who_called(admin: Person, anna: Person) -> None:
    await open_admin(admin, "Записать клиента", "Стрижка, 60", "11 января", "10:00")
    assert admin.text == "Имя клиента?"
    await admin.send("Вера")
    await admin.send("-")
    assert "Проверьте запись" in admin.text
    await admin.press("Другое время", "10:30", "Подтвердить")
    assert "Клиент записан" in admin.text
    assert "напоминание от бота не придёт" in admin.text

    # The next client is asked about anew.
    await open_admin(admin, "Записать клиента", "Стрижка, 60", "11 января", "12:00")
    assert admin.text == "Имя клиента?"

    await anna.send("/start")
    await anna.press("Записаться", "Стрижка, 60", "11 января")
    assert "10:30" not in anna.buttons
    assert "11:30" in anna.buttons


async def test_move_and_cancel_clients_booking(admin: Person, anna: Person) -> None:
    await book(anna)
    await open_admin(admin, "Записи по дням")
    assert "Всего записей: 1" in admin.text
    await admin.press("12 января: 1", "12:00 Анна", "Перенести", "13 января", "11:00", "Подтвердить")
    assert "Запись перенесена" in admin.text
    assert "Администратор перенёс вашу запись" in anna.text
    assert "ср, 13 января, 11:00" in anna.text
    assert "Перенести или отменить" in anna.buttons

    await admin.press("Перенести или отменить", "Отменить запись", "Да, отменить")
    assert admin.text == "Запись отменена."
    assert "запись отменена: ср, 13 января, 11:00" in anna.text
    await admin.press("13 января")
    assert "Записей нет" in admin.text


async def test_admin_learns_that_the_client_was_not_told(
    admin: Person, anna: Person, telegram: FakeSession
) -> None:
    await book(anna)
    telegram.failures[anna.id] = TelegramForbiddenError
    await admin.press("Открыть запись", "Перенести", "13 января", "11:00", "Подтвердить")
    assert "Сообщить клиенту в Telegram не получилось" in admin.text
    await admin.press("Перенести или отменить", "Отменить запись", "Да, отменить")
    assert "Сообщить клиенту в Telegram не получилось" in admin.text


async def test_client_cancels_while_the_admin_is_moving(admin: Person, anna: Person) -> None:
    await book(anna)
    await admin.press("Открыть запись", "Перенести", "13 января", "11:00")
    confirm = admin.button("Подтвердить")
    await anna.press("Перенести или отменить", "Отменить запись", "Да, отменить")
    await admin.press_data(confirm)
    assert "прошла или отменена" in admin.text
    assert anna.text == "Запись отменена."


async def test_services(admin: Person, anna: Person) -> None:
    await open_admin(admin, "Услуги и цены", "Добавить услугу")
    await admin.send("Окрашивание")
    await admin.send("два часа")
    assert "Не подходит" in admin.text
    await admin.send("120")
    await admin.send("5 000")
    assert "120 мин, 5 000 ₽" in admin.text
    await admin.press("Цена")
    await admin.send("-1")
    assert "Не подходит" in admin.text
    await admin.send("0")
    await admin.press("Длительность")
    await admin.send("90")
    await admin.press("Название")
    await admin.send("Тонирование")
    assert "90 мин, бесплатно" in admin.text

    await anna.send("/start")
    await anna.press("Записаться")
    assert "Тонирование, 90 мин, бесплатно" in anna.buttons

    await admin.press("Скрыть от клиентов")
    assert "Показать клиентам" in admin.buttons
    await anna.press("В меню", "Записаться")
    assert "Тонирование, 90 мин, бесплатно" not in anna.buttons
    await admin.press("Назад")
    assert "(скрыта) Тонирование, 90 мин, бесплатно" in admin.buttons


async def test_working_hours(admin: Person, anna: Person) -> None:
    await open_admin(admin, "Часы работы", "вт:")
    await admin.send("с утра")
    assert "Не получилось разобрать" in admin.text
    await admin.send("10:00-11:00, 15:00-16:30")
    assert "вт: 10:00-11:00, 15:00-16:30" in admin.buttons
    await admin.press("ср:", "Сделать выходным")
    assert "ср: выходной" in admin.buttons

    await anna.send("/start")
    await anna.press("Записаться", "Стрижка, 60")
    assert "ср, 13 января" not in anna.buttons
    await anna.press("12 января")
    assert [time for time in anna.buttons if ":" in time] == ["10:00", "15:00", "15:30"]


async def test_days_off(admin: Person, anna: Person) -> None:
    await book(anna)
    await open_admin(admin, "Выходные дни", "Добавить выходные")
    await admin.send("вчера")
    assert "Не получилось разобрать" in admin.text
    await admin.send("12.01-14.01")
    assert "Прежние записи остались в силе" in admin.text
    assert len([day for day in admin.buttons if "января" in day]) == 3

    await anna.press("В меню", "Записаться", "Стрижка, 60")
    assert not {"вт, 12 января", "ср, 13 января", "чт, 14 января"} & set(anna.buttons)

    await admin.press("13 января")
    await anna.press("Назад", "Стрижка, 60")
    assert "ср, 13 января" in anna.buttons

    await open_admin(admin, "Записи по дням", "12 января: 1")
    assert "Выходной" in admin.text


async def test_any_button_or_command_drops_the_question(admin: Person, db: Database) -> None:
    await open_admin(admin, "Услуги и цены", "Стрижка, 60", "Название", "Назад")
    await admin.send("Не название")
    await admin.press("Управление", "Услуги и цены", "Стрижка, 60", "Название")
    await admin.send("/my")
    assert [service.name for service in await db.services(only_active=False)] == [
        "Стрижка",
        "Стрижка и борода",
        "Консультация",
    ]


@pytest.mark.parametrize("action", ["booking", "cancel_yes", "service", "day", "whatever"])
async def test_nonsense_from_an_admin_button(admin: Person, action: str) -> None:
    await admin.press_data(Admin(action=action, id=999).pack())
    assert admin.buttons
