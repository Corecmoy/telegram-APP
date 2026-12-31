"""Котопридурки webhook entrypoint for Vercel Python Functions."""
import asyncio
import hmac
import os

from fastapi import FastAPI, HTTPException, Request
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, Update

import bot as catcards

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()
SETUP_SECRET = os.getenv("SETUP_SECRET", "").strip()
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").strip().rstrip("/")

app = FastAPI(title="Котопридурки Telegram webhook")

_bot = None
_dispatcher = None
_init_lock = asyncio.Lock()


async def get_runtime():
    global _bot, _dispatcher

    if _bot is not None and _dispatcher is not None:
        return _bot, _dispatcher

    async with _init_lock:
        if _bot is None:
            if not BOT_TOKEN:
                raise HTTPException(status_code=503, detail="BOT_TOKEN is not configured")

            catcards.init_db()
            catcards.refresh_catalog()

            _bot = Bot(
                BOT_TOKEN,
                default=DefaultBotProperties(parse_mode=ParseMode.HTML),
            )
            _dispatcher = Dispatcher()
            _dispatcher.include_router(catcards.router)

    return _bot, _dispatcher


async def register_telegram_webhook():
    if not BOT_TOKEN or not WEBHOOK_URL or not WEBHOOK_SECRET:
        print("Котопридурки webhook setup skipped: required environment variables are missing")
        return

    bot, dp = await get_runtime()
    await bot.set_webhook(
        url=f"{WEBHOOK_URL}/webhook",
        secret_token=WEBHOOK_SECRET,
        allowed_updates=dp.resolve_used_update_types(),
        drop_pending_updates=False,
    )
    try:
        await bot.set_my_name(name="Котопридурки")
    except Exception as exc:
        # Telegram rate-limits profile-name changes; this must not block commands/webhook.
        print(f"Котопридурки set_my_name skipped: {type(exc).__name__}: {exc}")

    await bot.set_my_commands([
        BotCommand(command="start", description="Начать игру"),
        BotCommand(command="daily", description="Котик дня"),
        BotCommand(command="bonus", description="Ежедневные монеты"),
        BotCommand(command="quests", description="Ежедневные задания"),
        BotCommand(command="event", description="Сезонное событие"),
        BotCommand(command="collection", description="Моя коллекция"),
        BotCommand(command="duel", description="Дуэль с соперником"),
        BotCommand(command="shop", description="Магазин паков"),
        BotCommand(command="premium", description="Подписка Premium"),
        BotCommand(command="profile", description="Профиль"),
        BotCommand(command="top", description="Топ игроков"),
        BotCommand(command="terms", description="Пользовательское соглашение"),
        BotCommand(command="help", description="Справка по командам"),
    ])
    await bot.set_my_short_description(short_description=catcards.SHORT_DESCRIPTION)
    await bot.set_my_description(description=catcards.DESCRIPTION)
    print(f"Котопридурки Telegram webhook registered: {WEBHOOK_URL}/webhook")
    catcards.start_media_preload(bot)
    catcards.start_maintenance()


@app.on_event("startup")
async def startup_register_webhook():
    try:
        await register_telegram_webhook()
    except Exception as exc:
        # Keep the HTTP service available; Render logs expose the precise Telegram/API error.
        print(f"Котопридурки webhook registration failed: {type(exc).__name__}: {exc}")


@app.get("/")
async def home():
    return {"service": "Котопридурки", "mode": "webhook", "ok": True}


@app.get("/health")
async def health():
    return {"ok": True, "service": "Котопридурки"}


@app.get("/setup")
async def setup_webhook(key: str):
    if not SETUP_SECRET or not hmac.compare_digest(key, SETUP_SECRET):
        raise HTTPException(status_code=403, detail="Forbidden")
    if not WEBHOOK_URL:
        raise HTTPException(status_code=503, detail="WEBHOOK_URL is not configured")
    if not WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="WEBHOOK_SECRET is not configured")

    await register_telegram_webhook()
    return {"ok": True, "webhook": f"{WEBHOOK_URL}/webhook"}


@app.post("/webhook")
async def telegram_webhook(request: Request):
    if not WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="WEBHOOK_SECRET is not configured")
    supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not hmac.compare_digest(supplied, WEBHOOK_SECRET):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")

    bot, dp = await get_runtime()
    payload = await request.json()
    update = Update.model_validate(payload, context={"bot": bot})
    await dp.feed_update(bot, update)
    return {"ok": True}
