"""`python -m bot` as a separate process, talking HTTP to a small imitation of the Bot API."""

import asyncio
import os
import signal
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from aiogram.types import BotFullInfo
from aiohttp import web

ROOT = Path(__file__).parent.parent
TOKEN = "123456:test-token"
# getMe returns a dozen flags, and aiogram insists on every one of them.
BOT_FLAGS = [name for name, field in BotFullInfo.model_fields.items() if field.is_required()]


class BotApi:
    def __init__(self) -> None:
        self.updates: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.sent: asyncio.Queue[dict[str, str]] = asyncio.Queue()
        self.url = ""

    async def handle(self, request: web.Request) -> web.Response:
        if request.match_info["token"] != TOKEN:
            error = {"ok": False, "error_code": 401, "description": "Unauthorized"}
            return web.json_response(error, status=401)
        form = {key: str(value) for key, value in (await request.post()).items()}
        result: Any = True
        match request.match_info["method"]:
            case "getMe":
                result = {"id": 123456, "is_bot": True, "first_name": "Bot", "username": "test_bot"}
                result = dict.fromkeys(BOT_FLAGS, False) | result
            case "getUpdates":
                try:
                    result = [await asyncio.wait_for(self.updates.get(), 0.2)]
                except TimeoutError:
                    result = []
            case "sendMessage":
                self.sent.put_nowait(form)
                chat = {"id": int(form["chat_id"]), "type": "private"}
                result = {"message_id": 1, "date": 1, "chat": chat, "text": form["text"]}
        return web.json_response({"ok": True, "result": result})

    def write(self, text: str) -> None:
        user = {"id": 7, "is_bot": False, "first_name": "Someone"}
        message = {
            "message_id": 1,
            "date": 1,
            "chat": {"id": 7, "type": "private"},
            "from": user,
            "text": text,
        }
        self.updates.put_nowait({"update_id": 1, "message": message})


@pytest.fixture
async def api() -> AsyncIterator[BotApi]:
    api = BotApi()
    app = web.Application()
    app.router.add_post("/bot{token}/{method}", api.handle)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    api.url = f"http://127.0.0.1:{port}"
    yield api
    await runner.cleanup()


@asynccontextmanager
async def running(tmp_path: Path, **env: str) -> AsyncIterator[asyncio.subprocess.Process]:
    process = await asyncio.create_subprocess_exec(
        *(sys.executable, "-m", "bot"),
        cwd=ROOT,
        env={**os.environ, "DB_PATH": str(tmp_path / "booking.db"), "PYTHONUTF8": "1", **env},
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        yield process
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no SIGTERM")
async def test_starts_answers_and_stops_cleanly(api: BotApi, tmp_path: Path) -> None:
    async with running(tmp_path, BOT_TOKEN=TOKEN, TELEGRAM_API_URL=api.url) as process:
        api.write("/start")
        answer = await asyncio.wait_for(api.sent.get(), 10)
        assert answer["chat_id"] == "7"
        assert "Здесь можно записаться" in answer["text"]
        process.send_signal(signal.SIGTERM)
        _, log = await asyncio.wait_for(process.communicate(), 10)
    assert process.returncode == 0, log.decode()
    assert TOKEN not in log.decode()
    assert "Traceback" not in log.decode()


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"BOT_TOKEN": ""}, "BOT_TOKEN не задан"),
        ({"BOT_TOKEN": "oops"}, "не принял BOT_TOKEN"),
        ({"BOT_TOKEN": "1:wrong"}, "не принял BOT_TOKEN"),
        ({"BOT_TOKEN": TOKEN, "TIMEZONE": "Mars/Base"}, "TIMEZONE"),
        ({"BOT_TOKEN": TOKEN, "ADMIN_IDS": "@kotik"}, "ADMIN_IDS"),
        ({"BOT_TOKEN": TOKEN, "SLOT_STEP_MINUTES": "1"}, "SLOT_STEP_MINUTES"),
    ],
)
async def test_wrong_settings_are_explained(
    api: BotApi, tmp_path: Path, env: dict[str, str], message: str
) -> None:
    async with running(tmp_path, TELEGRAM_API_URL=api.url, **env) as process:
        _, log = await asyncio.wait_for(process.communicate(), 10)
    assert process.returncode == 1
    assert message in log.decode()
    assert "Traceback" not in log.decode()
