"""
main.py — EduBot entry point.

Usage:
    python main.py
"""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from bot.handlers import admin, common, parent, registration, student, teacher
from bot.middlewares.role_middleware import UserMiddleware
from config import settings
from database.engine import init_db
from scheduler.jobs import setup_scheduler

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
log = logging.getLogger(__name__)


async def main() -> None:
    log.info("EduBot starting …")

    # ── Database ──────────────────────────────────────────────────────────────
    await init_db()
    log.info("Database initialised.")

    # ── Bot & Dispatcher ──────────────────────────────────────────────────────
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    # Use Redis storage in production:
    # from aiogram.fsm.storage.redis import RedisStorage
    # storage = RedisStorage.from_url("redis://localhost")
    storage = MemoryStorage()
    dp = Dispatcher(storage=storage)

    # ── Global middleware ─────────────────────────────────────────────────────
    dp.update.middleware(UserMiddleware())

    # ── Routers (order matters: specific before generic) ──────────────────────
    dp.include_router(registration.router)
    dp.include_router(admin.router)
    dp.include_router(teacher.router)
    dp.include_router(student.router)
    dp.include_router(parent.router)
    dp.include_router(common.router)  # fallback must be last

    # ── Scheduler ─────────────────────────────────────────────────────────────
    scheduler = setup_scheduler(bot)
    scheduler.start()
    log.info("Scheduler started.")

    # ── Start polling ─────────────────────────────────────────────────────────
    try:
        log.info("Bot polling started.")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()
        log.info("Bot stopped.")


if __name__ == "__main__":
    asyncio.run(main())
