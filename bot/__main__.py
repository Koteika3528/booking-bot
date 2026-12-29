"""Entry point: python -m bot"""

import asyncio
import logging
import sys
from contextlib import suppress

from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.utils.token import TokenValidationError
from dotenv import load_dotenv

from bot import reminders
from bot.app import build_bot, build_dispatcher, set_commands
from bot.config import ConfigError, Settings
from bot.db import Database
from bot.desk import Desk

log = logging.getLogger("bot")


async def main(settings: Settings) -> None:
    if not settings.admin_ids:
        log.warning("ADMIN_IDS пуст: управлять записью некому. Отправьте боту /id и впишите число в .env")
    bot = build_bot(settings)
    db = await Database.open(settings.db_path)
    desk = Desk(db, settings)
    reminding = None
    try:
        dispatcher = build_dispatcher(desk)
        await set_commands(bot, settings)
        reminding = asyncio.create_task(reminders.run(bot, desk))
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
    finally:
        if reminding:
            reminding.cancel()
            with suppress(asyncio.CancelledError):
                await reminding
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    load_dotenv()
    try:
        asyncio.run(main(Settings.from_env()))
    except ConfigError as error:
        sys.exit(f"Ошибка в настройках. {error}")
    except (TokenValidationError, TelegramUnauthorizedError):
        sys.exit("Telegram не принял BOT_TOKEN. Проверьте, что токен скопирован целиком.")
