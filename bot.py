"""
🐾 Котопридурки — коллекционный Telegram-бот с котиками
Стек: Python 3.10+, aiogram 3.x, SQLite, оплата Telegram Stars (XTR)

Запуск:
    export BOT_TOKEN="123456:ABC..."
    python bot.py
"""

import asyncio
import logging
from html import escape as html_escape
import os
import random
import re
import sqlite3
import time
from datetime import datetime, timezone, timedelta
from collections import namedtuple
from contextlib import closing

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BufferedInputFile,
    BotCommand,
    CallbackQuery,
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

# ============================================================
#  НАСТРОЙКИ
# ============================================================
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
DB_PATH = os.getenv("DB_PATH", "catcards.db")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
CURRENCY = "XTR"  # Telegram Stars
MEDIA_MAX_BYTES = 2 * 1024 * 1024
_media_preload_task = None

START_COINS = 100
DAILY_COOLDOWN = 24 * 3600
PREMIUM_DAILY_COOLDOWN = 6 * 3600
PREMIUM_DAYS = 30
PREMIUM_STARS = 100
DUEL_REWARD_RATIO = 0.5
COIN_DAILY_REWARD = 100
COIN_DAILY_COOLDOWN = 24 * 3600
DUEL_COOLDOWN = 60 * 60
COIN_PACKS = {
    "coins_basic": {"title": "🐾 Стартовый котопак", "cost": 250, "count": 3, "min": "common"},
    "coins_rare": {"title": "💎 Редкий котопак", "cost": 750, "count": 3, "min": "rare"},
}
QUESTS = {
    "daily_cat": {"title": "Забрать котика дня", "target": 1, "reward": 60, "emoji": "🎁"},
    "duel": {"title": "Победить в двух дуэлях", "target": 2, "reward": 100, "emoji": "⚔️"},
    "collection": {"title": "Собрать пять карточек", "target": 5, "reward": 80, "emoji": "🃏"},
}
# Telegram ID админов через запятую, например: ADMIN_IDS=123456789,987654321
ADMIN_IDS = {5900403737} | {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}

SUPPORT_CONTACT = os.getenv("SUPPORT_CONTACT", "@scuchnoo4en")

SHORT_DESCRIPTION = "🐾 Карточные котики, дуэли и паки за ⭐ Telegram Stars"
DESCRIPTION = (
    "🐾 Котопридурки — коллекционная игра с котиками!\n\n"
    "🎁 /daily — бесплатный котик\n"
    "💰 /bonus — ежедневные монеты\n"
    "📋 /quests — ежедневные задания\n"
    "⚔️ /duel — дуэли, монеты и опыт\n"
    "🛒 /shop — паки за монеты или Telegram Stars\n"
    "⭐ /premium — ускорение и бонусы\n\n"
    "Основная игра доступна без доната. Нажми /start!"
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("catcards")
router = Router(name="catcards")

# Keep only one replaceable navigation screen per chat. Rewards, invoices and
# card drops are sent separately and are deliberately never auto-deleted here.
SCREEN_MESSAGE_IDS: dict[int, int] = {}
MAX_TRACKED_SCREEN_CHATS = 1000
MEDIA_CACHE_MAX_ITEMS = 24
MEDIA_CACHE_MAX_BYTES = 32 * 1024 * 1024
MAINTENANCE_INTERVAL = 24 * 3600
OWNER_ID = 5900403737
_maintenance_task = None


async def send_screen(msg: Message, text: str, reply_markup=None) -> Message:
    chat_id = msg.chat.id
    previous_id = SCREEN_MESSAGE_IDS.get(chat_id)
    if previous_id:
        try:
            await msg.bot.delete_message(chat_id=chat_id, message_id=previous_id)
        except Exception as exc:
            log.debug("Previous screen %s was not deleted: %s", previous_id, exc)
    sent = await msg.answer(text, reply_markup=reply_markup)
    SCREEN_MESSAGE_IDS[chat_id] = sent.message_id
    while len(SCREEN_MESSAGE_IDS) > MAX_TRACKED_SCREEN_CHATS:
        SCREEN_MESSAGE_IDS.pop(next(iter(SCREEN_MESSAGE_IDS)))
    return sent


class AutoDeleteCommandMiddleware(BaseMiddleware):
    """Delete processed slash-commands after handlers finish (private chats only)."""
    async def __call__(self, handler, event, data):
        result = await handler(event, data)
        if (
            isinstance(event, Message)
            and event.chat.type == "private"
            and (
                (event.text and event.text.lstrip().startswith("/"))
                or (event.caption and event.caption.lstrip().startswith("/"))
            )
            and not event.successful_payment
        ):
            try:
                await event.delete()
            except Exception as exc:
                log.debug("Could not remove processed command message: %s", exc)
        return result


router.message.outer_middleware(AutoDeleteCommandMiddleware())


@router.my_chat_member()
async def reject_group_addition(update: ChatMemberUpdated) -> None:
    """Immediately leave any group/supergroup the bot is added to."""
    chat = update.chat
    if chat.type not in ("group", "supergroup"):
        return
    old_status = update.old_chat_member.status
    new_status = update.new_chat_member.status
    if old_status in ("left", "kicked") and new_status in ("member", "administrator"):
        try:
            await update.bot.leave_chat(chat.id)
            log.warning("Rejected group addition and left chat_id=%s", chat.id)
        except Exception:
            log.exception("Could not leave group chat_id=%s after being added", chat.id)


# ============================================================
#  КАТАЛОГ КОТИКОВ И РЕДКОСТЕЙ
# ============================================================
RARITIES = {
    "common":    {"name": "Обычный",     "emoji": "⚪", "weight": 60},
    "rare":      {"name": "Редкий",      "emoji": "🔵", "weight": 28},
    "epic":      {"name": "Эпический",   "emoji": "🟣", "weight": 9},
    "legendary": {"name": "Легендарный", "emoji": "🟡", "weight": 3},
}
RARITY_ORDER = list(RARITIES)

Cat = namedtuple("Cat", "id name emoji rarity attack file_id", defaults=(None,))

BASE_CATS = [
    Cat(1,  "Мурзик",         "🐱", "common",    9),
    Cat(2,  "Барсик",         "🐈", "common",   11),
    Cat(3,  "Пушок",          "😺", "common",    8),
    Cat(4,  "Снежок",         "😸", "common",   10),
    Cat(5,  "Рыжик",          "🐯", "rare",     18),
    Cat(6,  "Чернильница",    "😼", "rare",     20),
    Cat(7,  "Сэр Бублик",     "😹", "rare",     16),
    Cat(8,  "Мадам Шанель",   "😻", "epic",     30),
    Cat(9,  "Гром",           "😾", "epic",     34),
    Cat(10, "Кот-Император",  "🦁", "legendary", 52),
    Cat(11, "Космокот",       "🚀", "legendary", 58),
]
# ---------- Мемные котики (150 шт.) ----------
# Формат строки: название|эмодзи|редкость. id и атака считаются автоматически.
_MEME_RAW = """
Кот-капуста|🥬|common
Кот-сосиска|🌭|common
Кот в коробке|📦|common
Кот-блинчик|🥞|common
Кот-тостер|🍞|common
Кот-пицца|🍕|common
Кот-носок|🧦|common
Кот-подушка|🛏️|common
Кот-лужа|💧|common
Ленивый кот|😴|common
Кот-багет|🥖|common
Кот-пончик|🍩|common
Кот-капучино|☕|common
Кот-бургер|🍔|common
Кот-клубок|🧶|common
Кот-бублик|🥯|common
Кот-тапок|🩴|common
Кот-огурец|🥒|common
Кот-рулетик|🌯|common
Кот-зонт|☂️|common
Кот-арбуз|🍉|common
Кот-банан|🍌|common
Кот-лимон|🍋|common
Кот-вафля|🧇|common
Кот-мармелад|🍬|common
Кот-сыр|🧀|common
Кот-картошка|🥔|common
Кот-морковка|🥕|common
Кот-попкорн|🍿|common
Кот-блюдце|🫖|common
Кот-ковёр|🧺|common
Кот-диван|🛋️|common
Кот-будильник|⏰|common
Кот-чайник|🍵|common
Кот-кепка|🧢|common
Кот-шарф|🧣|common
Кот-варежка|🧤|common
Кот-ботинок|👢|common
Кот-зеркало|🪞|common
Кот-книга|📚|common
Кот-очки|👓|common
Кот-гитара|🎸|common
Кот-барабан|🥁|common
Кот-пингвин|🐧|common
Кот-бабочка|🦋|common
Кот-шляпа|🎩|common
Кот-шоколадка|🍫|common
Кот-леденец|🍭|common
Кот-печенька|🍪|common
Кот-гриб|🍄|common
Кот-ёжик|🦔|common
Кот-мышь|🐭|common
Кот-утка|🦆|common
Кот-лягушка|🐸|common
Кот-рыбка|🐟|common
Кот-овощ|🥦|common
Кот-мороженое|🍦|common
Кот-клюква|🍒|common
Кот-кактус|🌵|common
Кот-ромашка|🌼|common
Кот-облачко|☁️|common
Кот-снежинка|❄️|common
Кот-листик|🍃|common
Кот-жук|🐞|common
Кот-улитка|🐌|common
Кот-ёлочка|🎄|common
Кот-тыква|🎃|common
Кот-сова|🦉|common
Кот-пират|🏴|common
Кот-ковбой|🤠|common
Кот-почтальон|✉️|common
Кот-дворник|🧹|common
Кот-доктор|💉|common
Кот-часовщик|⌚|common
Кот-пожарный|🚒|common
Кот-таксист|🚕|common
Кот-поезд|🚂|common
Кот-самолётик|🛩️|common
Кот-вертолёт|🚁|common
Кот-воздушный шар|🎈|common
Нян-кот|🌈|rare
Угрюмый кот|😾|rare
Кот с клавиатурой|⌨️|rare
Кот-бонго|🥁|rare
Длинный кот|📏|rare
Кот-сэндвич|🥪|rare
Пушин|🩷|rare
Мару|🛁|rare
Кот-джорты|🩳|rare
Кот-наушники|🎧|rare
Кот-рок-звезда|🎤|rare
Кот-хакер|💻|rare
Кот-детектив|🕵️|rare
Кот-повар|🍳|rare
Кот-музыкант|🎷|rare
Кот-художник|🎨|rare
Кот-учёный|🔬|rare
Кот-волшебник|🪄|rare
Кот-ниндзя|🥷|rare
Кот-капитан|⚓|rare
Кот-аристократ|🎩|rare
Кот-гонщик|🏎️|rare
Кот-футболист|⚽|rare
Кот-боксёр|🥊|rare
Кот-йог|🧘|rare
Кот-стример|📺|rare
Кот-скейтер|🛹|rare
Кот-сёрфер|🏄|rare
Кот-лыжник|⛷️|rare
Кот-рыбак|🎣|rare
Кот-садовник|🌻|rare
Кот-фермер|🌾|rare
Кот-иллюзионист|🎴|rare
Кот-мим|🎭|rare
Кот-вампир|🧛|rare
Кот-призрак|👻|rare
Кот-феникс|🔥|rare
Кот-ледокол|🧊|rare
Кот-зомби|🧟|rare
Кот-самурай|🗡️|rare
Кот-дракон|🐉|epic
Кот-единорог|🦄|epic
Кот-русалка|🧜|epic
Кот-грифон|🦅|epic
Кот-сфинкс|🏺|epic
Кот-чародей|🔮|epic
Кот-маг|🧙|epic
Кот-адмирал|🚢|epic
Кот-генерал|🎖️|epic
Кот-гладиатор|🏛️|epic
Кот-викинг|🪓|epic
Кот-рыцарь|🛡️|epic
Кот-пилот|✈️|epic
Кот-дирижёр|🎼|epic
Кот-поэт|📜|epic
Кот-мыслитель|🧠|epic
Кот-гуру|🕉️|epic
Кот-шаман|🪶|epic
Кот-громовержец|⚡|epic
Кот-робот|🤖|epic
Кот-инопланетянин|👽|epic
Кот-шеф-повар|🍽️|epic
Кот-Владыка|👑|legendary
Кот-Бог Мяу|☀️|legendary
Кот-Титан|🌋|legendary
Кот-Вселенная|🌌|legendary
Кот-Тьма|🌑|legendary
Кот-Свет|✨|legendary
Кот-Время|⏳|legendary
Кот-Вечность|♾️|legendary
Леди Нян|🌈|rare
Мисс Пушинка|🩷|rare
Принцесса Мяу|👸|epic
Мадам Кексик|🧁|rare
Кошка-лапка|🐾|common
Мисс Шерсть|🎀|rare
Баронесса Мурка|🏰|epic
Королева Усов|👑|legendary
Тётушка Мурлыка|🌺|rare
Мисс Тапочка|👠|common
Фрекен Мяу|🍰|rare
Дива Бублик|🎤|rare
Кошка-модница|👗|rare
Мисс Зевота|🥱|common
Сеньорита Мяу|💃|rare
Леди Мокко|🧋|common
Мисс Клубок|🧵|common
Герцогиня Мурка|🦢|epic
Кошка-поэтесса|✍️|rare
Мисс Сосиска|🌭|common
Госпожа Лужа|🌧️|common
Леди Ленивица|🛌|common
Мадам Мармеладка|🍮|rare
Мисс Вафелька|🧇|common
Королева Мурлыка|💎|legendary
"""

# Реальные мемные коты. ID 2000+ не пересекаются со старыми коллекциями и кастомными котами.
REAL_MEME_CATS = [
    Cat(2000, "Longcat", "📏", "common", 10),
    Cat(2001, "Кот в очках — мемный образ", "🕶️", "rare", 19),
    Cat(2002, "Lil Bub", "😺", "epic", 32),
    Cat(2003, "Grumpy Cat — портрет", "😾", "legendary", 55),
    Cat(2004, "Grumpy Cat — сонный режим", "😴", "common", 12),
    Cat(2005, "Grumpy Cat — VidCon", "📸", "rare", 21),
    Cat(2006, "Maru — кот-Будда", "🧘", "epic", 34),
    Cat(2007, "Maru — прогулка в Осаке", "🎌", "rare", 20),
    Cat(2008, "Lil Bub — космический портрет", "🌌", "legendary", 58),
    Cat(2009, "Grumpy Cat — на сцене", "🎤", "rare", 22),
    Cat(2010, "Grumpy Cat — крупный план", "🔎", "epic", 36),
    Cat(2011, "Grumpy Cat — звезда VidCon", "⭐", "legendary", 60),
    # Big Floppa / Шлёпа — разные реальные фотографии одного каракала.
    Cat(2012, "Шлёпа — домашний портрет", "🐆", "common", 13),
    Cat(2013, "Шлёпа — важный взгляд", "👑", "rare", 22),
    Cat(2014, "Шлёпа — крупный план", "🔍", "epic", 37),
    Cat(2015, "Шлёпа — редкий кадр", "🌟", "legendary", 62),
    Cat(2016, "Шлёпа и Джастин", "🤝", "epic", 39),
    # Дополнительные фотографии настоящего Maru и его окружения.
    Cat(2017, "Maru — Осака 2024", "🏯", "epic", 35),
    Cat(2018, "Maru и Kogo", "🐾", "rare", 23),
    # Komaru — отдельный кот, не путать с Maru.
    Cat(2019, "Komaru — игровой момент", "🎾", "rare", 21),
    # Ранние интернет-мемы: Serious Cat и арт-версия Ceiling Cat.
    Cat(2020, "Serious Cat — деловой портрет", "🧐", "rare", 24),
    Cat(2021, "Serious Cat — крупный план", "💼", "epic", 40),
    Cat(2022, "Ceiling Cat — музейная версия", "👁️", "legendary", 65),
    # Nora the Piano Cat — реальная знаменитая кошка из вирусного видео.
    Cat(2023, "Nora — пианистка", "🎹", "epic", 42),
    # Socks — знаменитый кот семьи Клинтон из архива Белого дома.
    Cat(2024, "Socks — газон Белого дома", "🏛️", "common", 14),
    Cat(2025, "Socks — официальный портрет", "📸", "rare", 25),
    Cat(2026, "Socks — за президентским столом", "🪑", "legendary", 67),
]

MEME_IMAGE_SOURCES = {
    2000: {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/8/8a/Longcat_%286435769739%29.jpg/960px-Longcat_%286435769739%29.jpg",
        "credit": "Dwight Sipler", "license": "CC BY 2.0",
        "source": "https://commons.wikimedia.org/wiki/File:Longcat_(6435769739).jpg",
    },
    2001: {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/4/42/Cat_wearing_sunglasses.jpg/960px-Cat_wearing_sunglasses.jpg",
        "credit": "Smirkybec", "license": "CC BY-SA 4.0",
        "source": "https://commons.wikimedia.org/wiki/File:Cat_wearing_sunglasses.jpg",
    },
    2002: {
        "url": "https://upload.wikimedia.org/wikipedia/commons/b/b8/Lil-Bub-2013_%28cropped%29.jpg",
        "credit": "Joyful Noise Recordings", "license": "CC BY-SA 4.0",
        "source": "https://commons.wikimedia.org/wiki/File:Lil-Bub-2013_(cropped).jpg",
    },
    2003: {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/d/dc/Grumpy_Cat_%2814556024763%29_%28cropped%29.jpg/960px-Grumpy_Cat_%2814556024763%29_%28cropped%29.jpg",
        "credit": "Gage Skidmore", "license": "CC BY-SA 2.0",
        "source": "https://commons.wikimedia.org/wiki/File:Grumpy_Cat_(14556024763)_(cropped).jpg",
    },
    2004: {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e2/Grumpy_Cat_%2814351394877%29.jpg/960px-Grumpy_Cat_%2814351394877%29.jpg",
        "credit": "Gage Skidmore", "license": "CC BY-SA 2.0",
        "source": "https://commons.wikimedia.org/wiki/File:Grumpy_Cat_(14351394877).jpg",
    },
    2005: {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a0/Grumpy_Cat_%2814349262900%29.jpg/960px-Grumpy_Cat_%2814349262900%29.jpg",
        "credit": "Gage Skidmore", "license": "CC BY-SA 2.0",
        "source": "https://commons.wikimedia.org/wiki/File:Grumpy_Cat_(14349262900).jpg",
    },
    2006: {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/7/7a/Maru_the_Buddha_cat.jpg/500px-Maru_the_Buddha_cat.jpg",
        "credit": "Immanuelle", "license": "CC BY 4.0",
        "source": "https://commons.wikimedia.org/wiki/File:Maru_the_Buddha_cat.jpg",
    },
    2007: {
        "url": "https://upload.wikimedia.org/wikipedia/commons/thumb/c/c2/Maru_the_Cat_in_Osaka.jpg/960px-Maru_the_Cat_in_Osaka.jpg",
        "credit": "Immanuelle", "license": "CC BY 4.0",
        "source": "https://commons.wikimedia.org/wiki/File:Maru_the_Cat_in_Osaka.jpg",
    },
    2008: {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3b/Lil-Bub-2013.jpg/960px-Lil-Bub-2013.jpg",
        "credit": "Joyful Noise Recordings", "license": "CC BY-SA 4.0",
        "source": "https://commons.wikimedia.org/wiki/File:Lil-Bub-2013.jpg",
    },
    2009: {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1f/Grumpy_Cat_%2814534417224%29.jpg/960px-Grumpy_Cat_%2814534417224%29.jpg",
        "credit": "Gage Skidmore", "license": "CC BY-SA 2.0",
        "source": "https://commons.wikimedia.org/wiki/File:Grumpy_Cat_(14534417224).jpg",
    },
    2010: {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e0/Grumpy_Cat_%2814512777426%29.jpg/960px-Grumpy_Cat_%2814512777426%29.jpg",
        "credit": "Gage Skidmore", "license": "CC BY-SA 2.0",
        "source": "https://commons.wikimedia.org/wiki/File:Grumpy_Cat_(14512777426).jpg",
    },
    2011: {
        "url": "https://thumb.wikimedia.org/wikipedia/commons/thumb/e/ee/Grumpy_Cat_by_Gage_Skidmore.jpg/960px-Grumpy_Cat_by_Gage_Skidmore.jpg",
        "credit": "Gage Skidmore", "license": "CC BY-SA 3.0",
        "source": "https://commons.wikimedia.org/wiki/File:Grumpy_Cat_by_Gage_Skidmore.jpg",
    },
    2012: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/Big_Floppa_10.jpg?width=900",
        "credit": "Prozhony", "license": "CC BY-SA 4.0",
        "source": "https://commons.wikimedia.org/wiki/File:Big_Floppa_10.jpg",
    },
    2013: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/Big_Floppa_12.jpg?width=900",
        "credit": "Prozhony", "license": "CC BY-SA 4.0",
        "source": "https://commons.wikimedia.org/wiki/File:Big_Floppa_12.jpg",
    },
    2014: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/Big_Floppa_1790.jpg?width=900",
        "credit": "Prozhony", "license": "CC BY-SA 4.0",
        "source": "https://commons.wikimedia.org/wiki/File:Big_Floppa_1790.jpg",
    },
    2015: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/Big_Floppa_1791.jpg?width=900",
        "credit": "Prozhony", "license": "CC BY-SA 4.0",
        "source": "https://commons.wikimedia.org/wiki/File:Big_Floppa_1791.jpg",
    },
    2016: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/Justin_and_Gregory.jpg?width=900",
        "credit": "Prozhony", "license": "CC BY-SA 4.0",
        "source": "https://commons.wikimedia.org/wiki/File:Justin_and_Gregory.jpg",
    },
    2017: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/Maru_the_Cat_in_Osaka.jpg?width=900",
        "credit": "Immanuelle", "license": "CC BY 4.0",
        "source": "https://commons.wikimedia.org/wiki/File:Maru_the_Cat_in_Osaka.jpg",
    },
    2018: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/Maru_and_Kogo_2.jpg?width=900",
        "credit": "Immanuelle", "license": "CC BY 4.0",
        "source": "https://commons.wikimedia.org/wiki/File:Maru_and_Kogo_2.jpg",
    },
    2019: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/Komarucat.jpg?width=900",
        "credit": "Dimonfox12", "license": "CC0 1.0",
        "source": "https://commons.wikimedia.org/wiki/File:Komarucat.jpg",
    },
    2020: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/BusinessCat_(236670416).jpg?width=900",
        "credit": "Paulo Ordoveza", "license": "CC BY 2.0",
        "source": "https://commons.wikimedia.org/wiki/File:BusinessCat_(236670416).jpg",
    },
    2021: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/BusinessCat_2006_(cropped).jpg?width=900",
        "credit": "Paulo Ordoveza", "license": "CC BY 2.0",
        "source": "https://commons.wikimedia.org/wiki/File:BusinessCat_2006_(cropped).jpg",
    },
    2022: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/Eva_and_Franco_Mattes,_Ceiling_Cat.jpg?width=900",
        "credit": "Eva & Franco Mattes; photo by Katherine Du Tiel", "license": "CC0 1.0",
        "source": "https://commons.wikimedia.org/wiki/File:Eva_and_Franco_Mattes,_Ceiling_Cat.jpg",
    },
    2023: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/NoraPianoCat.jpg?width=900",
        "credit": "Burnell Yow!", "license": "CC BY-SA 3.0",
        "source": "https://commons.wikimedia.org/wiki/File:NoraPianoCat.jpg",
    },
    2024: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/Socks_the_Cat.jpg?width=900",
        "credit": "Barbara Kinney / Clinton Presidential Library & Museum", "license": "Public domain (US federal work)",
        "source": "https://commons.wikimedia.org/wiki/File:Socks_the_Cat.jpg",
    },
    2025: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/Socks_the_Cat_Official_Portrait.jpg?width=900",
        "credit": "Sharon Farmer / Clinton Presidential Library & Museum", "license": "Public Domain Mark 1.0",
        "source": "https://commons.wikimedia.org/wiki/File:Socks_the_Cat_Official_Portrait.jpg",
    },
    2026: {
        "url": "https://commons.wikimedia.org/wiki/Special:FilePath/Socks_and_the_President's_Desk.jpg?width=900",
        "credit": "U.S. National Archives", "license": "No known copyright restrictions",
        "source": "https://commons.wikimedia.org/wiki/File:Socks_and_the_President's_Desk.jpg",
    },
}

ATTACK_RANGE = {
    "common": (5, 13),
    "rare": (14, 24),
    "epic": (26, 38),
    "legendary": (45, 62),
}


def _build_meme_cats(start_id: int = 12) -> list[Cat]:
    cats = []
    lines = [ln for ln in _MEME_RAW.strip().splitlines() if ln.strip()]
    for i, line in enumerate(lines):
        name, emoji, rarity = (part.strip() for part in line.split("|"))
        lo, hi = ATTACK_RANGE[rarity]
        attack = lo + (i * 37) % (hi - lo + 1)  # детерминированный разброс
        cats.append(Cat(start_id + i, name, emoji, rarity, attack))
    return cats


CATS = BASE_CATS + _build_meme_cats() + REAL_MEME_CATS
CAT_BY_ID = {c.id: c for c in CATS}


def refresh_catalog() -> None:
    """Пересобирает каталог: базовые + мемные + добавленные админом (из БД)."""
    global CATS, CAT_BY_ID
    CATS = BASE_CATS + _build_meme_cats() + REAL_MEME_CATS + load_custom_cats()
    CAT_BY_ID = {c.id: c for c in CATS}


async def cache_card_image(cat_id: int, session=None) -> bytes | None:
    """Downloads the exact image assigned to a real meme cat."""
    source = MEME_IMAGE_SOURCES.get(cat_id)
    if not source:
        return None
    with closing(db()) as conn:
        row = conn.execute("SELECT image_data FROM card_media WHERE cat_id = ?", (cat_id,)).fetchone()
        if row and row["image_data"]:
            return bytes(row["image_data"])

    if session is None:
        import aiohttp
        timeout = aiohttp.ClientTimeout(total=20)
        async with aiohttp.ClientSession(timeout=timeout) as own_session:
            return await cache_card_image(cat_id, own_session)

    try:
        # Wikimedia blocks generic aiohttp clients with HTTP 403. Identify the bot
        # and send a normal browser-like Accept header; keep downloads bounded.
        headers = {
            "User-Agent": "CatCardsBot/1.0 (Telegram collection bot; image attribution in each card)",
            "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
            "Referer": "https://commons.wikimedia.org/",
        }
        async with session.get(source['url'], headers=headers, allow_redirects=True) as response:
            if response.status != 200 or not response.headers.get("Content-Type", "").startswith("image/"):
                log.warning("Image source rejected card %s (HTTP %s)", cat_id, response.status)
                return None
            data = await response.read()
            if not data or len(data) > MEDIA_MAX_BYTES:
                return None
    except Exception as exc:
        log.warning("Image download failed for card %s: %s", cat_id, exc)
        return None

    with closing(db()) as conn, conn:
        conn.execute(
            "INSERT INTO card_media (cat_id, image_data, downloaded_at) VALUES (?, ?, ?) "
            "ON CONFLICT (cat_id) DO UPDATE SET image_data = EXCLUDED.image_data, downloaded_at = EXCLUDED.downloaded_at",
            (cat_id, data, int(time.time())),
        )
    return data


async def preload_card_images(bot=None) -> None:
    """Loads missing catalogue images in the background and stops at 100%."""
    import aiohttp
    timeout = aiohttp.ClientTimeout(total=20)
    connector = aiohttp.TCPConnector(limit=4, ttl_dns_cache=300)
    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        while True:
            catalogue = list(REAL_MEME_CATS)
            with closing(db()) as conn:
                rows = conn.execute("SELECT cat_id FROM card_media WHERE image_data IS NOT NULL AND LENGTH(image_data) > 0").fetchall()
            ready = {int(row["cat_id"]) for row in rows}
            missing = [cat.id for cat in catalogue if not cat.file_id and cat.id not in ready]
            total = sum(1 for cat in catalogue if not cat.file_id)
            if not missing:
                log.info("Card image cache ready: %s/%s available.", total, total)
                return
            batch = missing[:MEDIA_CACHE_MAX_ITEMS]
            semaphore = asyncio.Semaphore(3)
            async def worker(cid):
                async with semaphore:
                    return await cache_card_image(cid, session)
            results = await asyncio.gather(*(worker(cid) for cid in batch), return_exceptions=True)
            loaded = sum(1 for result in results if isinstance(result, bytes))
            log.info("Initial image cache warmed: %s images; remaining images load on demand.", loaded)
            return


def start_media_preload(bot=None) -> None:
    global _media_preload_task
    if _media_preload_task is None or _media_preload_task.done():
        _media_preload_task = asyncio.create_task(preload_card_images(bot))

PACKS = {
    "basic": {
        "title": "📦 Базовый пак", "stars": 50, "count": 3, "min": "common",
        "desc": "3 случайных котика из всех редкостей",
    },
    "rare": {
        "title": "💎 Редкий пак", "stars": 150, "count": 3, "min": "rare",
        "desc": "3 котика, минимум редкие",
    },
    "epic": {
        "title": "👑 Королевский пак", "stars": 400, "count": 4, "min": "epic",
        "desc": "4 котика, минимум эпические",
    },
}


# ============================================================
#  БАЗА ДАННЫХ
# ============================================================
class PostgresCompatConnection:
    """Small adapter so the existing game queries work with Neon Postgres."""
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        return self.connection.execute(sql.replace("?", "%s"), params)

    def executemany(self, sql, params_seq):
        return self.connection.executemany(sql.replace("?", "%s"), params_seq)

    def __enter__(self):
        self.connection.__enter__()
        return self

    def __exit__(self, exc_type, exc, tb):
        return self.connection.__exit__(exc_type, exc, tb)

    def close(self):
        self.connection.close()


def db():
    if DATABASE_URL:
        import psycopg
        from psycopg.rows import dict_row
        return PostgresCompatConnection(
            psycopg.connect(DATABASE_URL, row_factory=dict_row)
        )
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    if DATABASE_URL:
        with closing(db()) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id BIGINT PRIMARY KEY,
                    name TEXT,
                    coins INTEGER NOT NULL DEFAULT 100,
                    last_daily BIGINT NOT NULL DEFAULT 0,
                    premium_until BIGINT NOT NULL DEFAULT 0,
                    wins INTEGER NOT NULL DEFAULT 0
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS cards (
                    id BIGSERIAL PRIMARY KEY,
                    user_id BIGINT NOT NULL,
                    cat_id BIGINT NOT NULL,
                    obtained_at BIGINT NOT NULL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cards_user ON cards(user_id)")
            conn.execute("CREATE TABLE IF NOT EXISTS card_media (cat_id BIGINT PRIMARY KEY, image_data BYTEA NOT NULL, file_id TEXT, downloaded_at BIGINT NOT NULL)")
            # Upgrade older card_media tables created before Telegram file_id caching.
            conn.execute("ALTER TABLE card_media ADD COLUMN IF NOT EXISTS file_id TEXT")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS custom_cats (
                    id BIGSERIAL PRIMARY KEY,
                    name TEXT NOT NULL,
                    emoji TEXT NOT NULL,
                    rarity TEXT NOT NULL,
                    attack INTEGER NOT NULL,
                    file_id TEXT,
                    created_at BIGINT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS processed_payments (
                    charge_id TEXT PRIMARY KEY,
                    user_id BIGINT NOT NULL,
                    payload TEXT NOT NULL,
                    total_amount INTEGER NOT NULL,
                    currency TEXT NOT NULL,
                    created_at BIGINT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS event_claims (
                    user_id BIGINT NOT NULL,
                    event_id TEXT NOT NULL,
                    claimed_at BIGINT NOT NULL,
                    PRIMARY KEY (user_id, event_id)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS quest_progress (
                    user_id BIGINT NOT NULL, quest_date TEXT NOT NULL, quest_id TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0, claimed INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_id, quest_date, quest_id)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS bot_admins (
                    user_id BIGINT PRIMARY KEY, role TEXT NOT NULL DEFAULT 'admin',
                    added_at BIGINT NOT NULL, added_by BIGINT NOT NULL
                )
            """)
            conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_coin_daily BIGINT NOT NULL DEFAULT 0")
            conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_duel BIGINT NOT NULL DEFAULT 0")
            conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS xp INTEGER NOT NULL DEFAULT 0")
            conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS level INTEGER NOT NULL DEFAULT 1")
            conn.execute(
                "INSERT INTO bot_admins (user_id, role, added_at, added_by) VALUES (?, 'owner', ?, ?) "
                "ON CONFLICT (user_id) DO UPDATE SET role = 'owner'",
                (OWNER_ID, int(time.time()), OWNER_ID),
            )
            for admin_id in ADMIN_IDS:
                if admin_id != OWNER_ID:
                    conn.execute(
                        "INSERT INTO bot_admins (user_id, role, added_at, added_by) VALUES (?, 'admin', ?, ?) "
                        "ON CONFLICT (user_id) DO NOTHING",
                        (admin_id, int(time.time()), OWNER_ID),
                    )
        return

    with closing(db()) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id       INTEGER PRIMARY KEY,
                name          TEXT,
                coins         INTEGER NOT NULL DEFAULT 100,
                last_daily    INTEGER NOT NULL DEFAULT 0,
                premium_until INTEGER NOT NULL DEFAULT 0,
                wins          INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS cards (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL,
                cat_id      INTEGER NOT NULL,
                obtained_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_cards_user ON cards(user_id);
            CREATE TABLE IF NOT EXISTS card_media (cat_id INTEGER PRIMARY KEY, image_data BLOB NOT NULL, file_id TEXT, downloaded_at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS custom_cats (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT NOT NULL,
                emoji      TEXT NOT NULL,
                rarity     TEXT NOT NULL,
                attack     INTEGER NOT NULL,
                file_id    TEXT,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS processed_payments (
                charge_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                payload TEXT NOT NULL,
                total_amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS event_claims (
                user_id INTEGER NOT NULL,
                event_id TEXT NOT NULL,
                claimed_at INTEGER NOT NULL,
                PRIMARY KEY (user_id, event_id)
            );
            CREATE TABLE IF NOT EXISTS quest_progress (
                user_id INTEGER NOT NULL, quest_date TEXT NOT NULL, quest_id TEXT NOT NULL,
                progress INTEGER NOT NULL DEFAULT 0, claimed INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, quest_date, quest_id)
            );
            CREATE TABLE IF NOT EXISTS bot_admins (
                user_id INTEGER PRIMARY KEY, role TEXT NOT NULL DEFAULT 'admin',
                added_at INTEGER NOT NULL, added_by INTEGER NOT NULL
            );
            """
        )
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
        for column, definition in (
            ("last_coin_daily", "INTEGER NOT NULL DEFAULT 0"),
            ("last_duel", "INTEGER NOT NULL DEFAULT 0"),
            ("xp", "INTEGER NOT NULL DEFAULT 0"),
            ("level", "INTEGER NOT NULL DEFAULT 1"),
        ):
            if column not in existing:
                conn.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
    with closing(db()) as conn, conn:
        conn.execute(
            "INSERT INTO bot_admins (user_id, role, added_at, added_by) VALUES (?, 'owner', ?, ?) "
            "ON CONFLICT (user_id) DO UPDATE SET role = 'owner'",
            (OWNER_ID, int(time.time()), OWNER_ID),
        )
        for admin_id in ADMIN_IDS:
            if admin_id != OWNER_ID:
                conn.execute(
                    "INSERT INTO bot_admins (user_id, role, added_at, added_by) VALUES (?, 'admin', ?, ?) "
                    "ON CONFLICT (user_id) DO NOTHING",
                    (admin_id, int(time.time()), OWNER_ID),
                )


def run_maintenance() -> dict:
    """Prune disposable cache and expired daily quest rows; never delete player progress."""
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=14)).isoformat()
    with closing(db()) as conn, conn:
        quest_cur = conn.execute("DELETE FROM quest_progress WHERE quest_date < ?", (cutoff,))
        # Old Cataas cache is random and never matched the card. Clear only legacy IDs.
        # Custom uploaded cards start at 1000; new licensed meme cards start at 2000.
        conn.execute(
            "UPDATE card_media SET image_data = ?, file_id = NULL WHERE cat_id < 1000",
            (b"",),
        )
        media_rows = conn.execute(
            "SELECT cat_id, LENGTH(image_data) AS size FROM card_media "
            "WHERE image_data IS NOT NULL AND LENGTH(image_data) > 0 "
            "ORDER BY downloaded_at DESC, cat_id DESC"
        ).fetchall()
        keep_ids = set()
        kept_bytes = 0
        for row in media_rows:
            size = int(row["size"] or 0)
            if len(keep_ids) < MEDIA_CACHE_MAX_ITEMS and kept_bytes + size <= MEDIA_CACHE_MAX_BYTES:
                keep_ids.add(int(row["cat_id"]))
                kept_bytes += size
        removed = 0
        for row in media_rows:
            cat_id = int(row["cat_id"])
            if cat_id not in keep_ids:
                conn.execute("UPDATE card_media SET image_data = ? WHERE cat_id = ?", (b"", cat_id))
                removed += 1
    return {"old_quest_rows_removed": max(0, quest_cur.rowcount or 0),
            "media_blobs_evicted": removed, "media_cache_items": len(keep_ids),
            "media_cache_bytes": kept_bytes}


async def maintenance_loop() -> None:
    while True:
        try:
            stats = await asyncio.to_thread(run_maintenance)
            log.info("Scheduled maintenance complete: %s", stats)
        except Exception:
            log.exception("Scheduled maintenance failed")
        await asyncio.sleep(MAINTENANCE_INTERVAL)


def start_maintenance() -> None:
    global _maintenance_task
    if _maintenance_task is None or _maintenance_task.done():
        _maintenance_task = asyncio.create_task(maintenance_loop())


def get_user(uid: int, name: str) -> dict:
    with closing(db()) as conn, conn:
        if DATABASE_URL:
            conn.execute(
                "INSERT INTO users (user_id, name, coins) VALUES (?, ?, ?) ON CONFLICT (user_id) DO NOTHING",
                (uid, name, START_COINS),
            )
        else:
            conn.execute(
                "INSERT OR IGNORE INTO users (user_id, name, coins) VALUES (?, ?, ?)",
                (uid, name, START_COINS),
            )
        conn.execute("UPDATE users SET name = ? WHERE user_id = ?", (name, uid))
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
    return dict(row)


def update_user(uid: int, **fields) -> None:
    cols = ", ".join(f"{k} = ?" for k in fields)
    with closing(db()) as conn, conn:
        conn.execute(f"UPDATE users SET {cols} WHERE user_id = ?", (*fields.values(), uid))


def add_cards(uid: int, cat_ids: list[int]) -> None:
    now = int(time.time())
    with closing(db()) as conn, conn:
        conn.executemany(
            "INSERT INTO cards (user_id, cat_id, obtained_at) VALUES (?, ?, ?)",
            [(uid, cid, now) for cid in cat_ids],
        )


def user_cards(uid: int) -> list[Cat]:
    with closing(db()) as conn:
        rows = conn.execute("SELECT cat_id FROM cards WHERE user_id = ?", (uid,)).fetchall()
    cats = [CAT_BY_ID[r["cat_id"]] for r in rows if r["cat_id"] in CAT_BY_ID]
    return sorted(cats, key=lambda c: c.attack, reverse=True)


def top_players(limit: int = 10) -> list[dict]:
    with closing(db()) as conn:
        rows = conn.execute(
            "SELECT name, wins FROM users ORDER BY wins DESC, coins DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def is_premium(user: dict) -> bool:
    return user["premium_until"] > int(time.time())


def current_quest_date() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def add_xp(uid: int, amount: int) -> tuple[int, int]:
    with closing(db()) as conn, conn:
        row = conn.execute("SELECT xp, level FROM users WHERE user_id = ?", (uid,)).fetchone()
        xp, level = int(row["xp"]), int(row["level"])
        xp += amount
        while xp >= level * 100:
            xp -= level * 100
            level += 1
        conn.execute("UPDATE users SET xp = ?, level = ? WHERE user_id = ?", (xp, level, uid))
    return level, xp


def progress_quest(uid: int, quest_id: str, amount: int = 1) -> None:
    if quest_id not in QUESTS:
        return
    target = QUESTS[quest_id]["target"]
    with closing(db()) as conn, conn:
        conn.execute(
            "INSERT INTO quest_progress (user_id, quest_date, quest_id, progress, claimed) "
            "VALUES (?, ?, ?, ?, 0) ON CONFLICT (user_id, quest_date, quest_id) "
            "DO UPDATE SET progress = CASE WHEN quest_progress.progress + EXCLUDED.progress > ? "
            "THEN ? ELSE quest_progress.progress + EXCLUDED.progress END",
            (uid, current_quest_date(), quest_id, amount, target, target),
        )


def get_quest_progress(uid: int, quest_id: str) -> tuple[int, bool]:
    with closing(db()) as conn:
        row = conn.execute(
            "SELECT progress, claimed FROM quest_progress WHERE user_id = ? AND quest_date = ? AND quest_id = ?",
            (uid, current_quest_date(), quest_id),
        ).fetchone()
    return (int(row["progress"]), bool(row["claimed"])) if row else (0, False)


def claim_coin_daily(uid: int, name: str, now: int) -> bool:
    user = get_user(uid, name)
    reward = COIN_DAILY_REWARD + (50 if is_premium(user) else 0)
    with closing(db()) as conn, conn:
        cur = conn.execute(
            "UPDATE users SET last_coin_daily = ?, coins = coins + ? "
            "WHERE user_id = ? AND last_coin_daily <= ?",
            (now, reward, uid, now - COIN_DAILY_COOLDOWN),
        )
        return cur.rowcount == 1


def claim_quest_reward(uid: int, quest_id: str) -> int:
    quest = QUESTS.get(quest_id)
    if not quest:
        return 0
    with closing(db()) as conn, conn:
        cur = conn.execute(
            "UPDATE quest_progress SET claimed = 1 WHERE user_id = ? AND quest_date = ? "
            "AND quest_id = ? AND progress >= ? AND claimed = 0",
            (uid, current_quest_date(), quest_id, quest["target"]),
        )
        if cur.rowcount != 1:
            return 0
        conn.execute("UPDATE users SET coins = coins + ? WHERE user_id = ?", (quest["reward"], uid))
    add_xp(uid, 25)
    return quest["reward"]


# ============================================================
#  ИГРОВАЯ ЛОГИКА
# ============================================================
def draw_card(min_rarity: str = "common") -> Cat:
    # Старые карточки остаются в коллекциях, но больше не выпадают.
    pool = REAL_MEME_CATS + load_custom_cats()
    allowed = RARITY_ORDER[RARITY_ORDER.index(min_rarity):]
    available = {rarity: [cat for cat in pool if cat.rarity == rarity] for rarity in allowed}
    allowed = [rarity for rarity in allowed if available[rarity]]
    weights = [RARITIES[rarity]["weight"] for rarity in allowed]
    rarity = random.choices(allowed, weights=weights, k=1)[0]
    return random.choice(available[rarity])


def render_card(cat: Cat) -> str:
    r = RARITIES[cat.rarity]
    stars = "★" * (RARITY_ORDER.index(cat.rarity) + 1)
    credit = MEME_IMAGE_SOURCES.get(cat.id)
    attribution = (
        "\n<a href=\"" + credit["source"] + "\">Фото: "
        + credit["credit"] + " · " + credit["license"] + "</a>"
        if credit else ""
    )
    return (
        f"<b>{cat.emoji} {cat.name}</b>\n"
        f"{r['emoji']} {r['name']}  <code>{stars}</code>\n"
        f"⚔️ Атака: <b>{cat.attack}</b>{attribution}"
    )


def fmt_time(seconds: int) -> str:
    h, rem = divmod(max(seconds, 0), 3600)
    m = rem // 60
    return f"{h} ч {m} мин" if h else f"{m} мин"


# ============================================================
#  КЛАВИАТУРЫ
# ============================================================
def btn(text: str, data: str, style: str | None = None) -> InlineKeyboardButton:
    """Создаёт кнопку с семантическим цветом Telegram Bot API."""
    if style is None:
        if data.startswith(("buy:", "quest:claim", "event:claim")):
            style = "success"
        elif data.startswith(("admin:delete", "admin:ban", "admin:remove")):
            style = "danger"
        else:
            style = "primary"
    return InlineKeyboardButton(text=text, callback_data=data, style=style)


def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[btn("🏠 Главное меню", "menu:home", "primary")]])


def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [btn("🎁 Котик дня", "menu:daily", "success"), btn("💰 Ежедневный бонус", "menu:bonus", "success")],
        [btn("🃏 Коллекция", "menu:collection", "primary"), btn("⚔️ Дуэль", "menu:duel", "primary")],
        [btn("📋 Задания", "menu:quests", "success"), btn("🛒 Магазин", "menu:shop", "primary")],
        [btn("👤 Профиль", "menu:profile"), btn("🏆 Рейтинг", "menu:top")],
        [btn("⭐ Premium", "menu:premium", "success"), btn("🎉 События", "menu:events", "success")],
        [btn("📜 Помощь", "menu:help"), btn("📄 Правила", "menu:terms")],
    ])


def shop_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [btn(f"{p['title']} — {p['stars']} ⭐", f"buy:{key}", "success")]
        for key, p in PACKS.items()
    ]
    rows.extend([
        [btn(f"🐾 Стартовый пак — {COIN_PACKS['coins_basic']['cost']} 💰", "buy:coins_basic", "success")],
        [btn(f"💎 Редкий пак — {COIN_PACKS['coins_rare']['cost']} 💰", "buy:coins_rare", "success")],
        [btn(f"⭐ Premium — {PREMIUM_STARS} ⭐", "buy:premium", "success")],
        [btn("🏠 Главное меню", "menu:home", "primary")],
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def quests_keyboard(uid: int) -> InlineKeyboardMarkup:
    rows = []
    for key, quest in QUESTS.items():
        progress, claimed = get_quest_progress(uid, key)
        if progress >= quest["target"] and not claimed:
            rows.append([btn(f"🎁 Забрать: {quest['title']} (+{quest['reward']} 💰)", f"quest:claim:{key}", "success")])
    rows.append([btn("🏠 Главное меню", "menu:home", "primary")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ============================================================
#  ОТПРАВКА РАЗДЕЛОВ (общая логика для команд и кнопок)
# ============================================================
async def send_profile(msg: Message, uid: int, name: str) -> None:
    u = get_user(uid, name)
    cards = user_cards(uid)
    power = sum(c.attack for c in cards)
    premium = (
        f"⭐ до {time.strftime('%d.%m.%Y', time.localtime(u['premium_until']))}"
        if is_premium(u) else "нет"
    )
    level_xp = int(u["xp"])
    filled = min(10, level_xp // 10)
    progress = "🟦" * filled + "⬛" * (10 - filled)
    await send_screen(msg,
        "👤 <b>ПРОФИЛЬ ИГРОКА</b>\n"
        f"Привет, <b>{html_escape(name)}</b>! 🐾\n\n"
        f"🏅 <b>Уровень {u['level']}</b>\n"
        f"<code>{progress}</code>  <b>{level_xp}/100 XP</b>\n\n"
        "┌ <b>ТВОИ ПОКАЗАТЕЛИ</b>\n"
        f"├ 💰 Баланс: <b>{u['coins']}</b> монет\n"
        f"├ 🃏 Коллекция: <b>{len(cards)}</b> карт\n"
        f"├ ⚔️ Сила коллекции: <b>{power}</b>\n"
        f"└ 🏆 Побед: <b>{u['wins']}</b>\n\n"
        f"⭐ Premium: <b>{premium}</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [btn("🃏 Моя коллекция", "menu:collection", "primary"), btn("🏆 Рейтинг", "menu:top")],
            [btn("🛒 Магазин", "menu:shop", "success")],
            [btn("🏠 Главное меню", "menu:home", "primary")],
        ]),
    )


async def send_coin_daily(msg: Message, uid: int, name: str) -> None:
    now = int(time.time())
    user = get_user(uid, name)
    reward = COIN_DAILY_REWARD + (50 if is_premium(user) else 0)
    if claim_coin_daily(uid, name, now):
        await send_screen(msg,
            f"💰 <b>Ежедневный бонус получен!</b>\n\nНа баланс начислено <b>+{reward} монет</b>.",
            reply_markup=back_keyboard(),
        )
    else:
        left = int(user.get("last_coin_daily", 0)) + COIN_DAILY_COOLDOWN - now
        await send_screen(msg,f"⏳ Бонус уже забран. Следующий через <b>{fmt_time(left)}</b>.",
                         reply_markup=back_keyboard())


async def send_quests(msg: Message, uid: int) -> None:
    lines = ["📋 <b>ДОСКА ЗАДАНИЙ</b>", "<i>Обновление каждый день · время UTC</i>", ""]
    for key, quest in QUESTS.items():
        progress, claimed = get_quest_progress(uid, key)
        progress = min(progress, quest["target"])
        filled = int(progress * 8 / max(quest["target"], 1))
        bar = "🟩" * filled + "⬛" * (8 - filled)
        status = "✅ Награда получена" if claimed else ("🎁 Награда доступна" if progress >= quest["target"] else "🔄 Выполняется")
        lines.append(
            f"{quest['emoji']} <b>{quest['title']}</b>\n"
            f"<code>{bar}</code> <b>{progress}/{quest['target']}</b>\n"
            f"💰 Награда: <b>+{quest['reward']}</b> · {status}"
        )
    lines.append("\n<i>Выполняй задания обычной игрой — донат не требуется.</i>")
    await send_screen(msg,"\n\n".join(lines), reply_markup=quests_keyboard(uid))


def claim_daily_card(uid: int, name: str, now: int, cat_id: int) -> bool:
    """Atomically claims the daily reward and stores its card exactly once."""
    with closing(db()) as conn, conn:
        if DATABASE_URL:
            conn.execute(
                "INSERT INTO users (user_id, name, coins) VALUES (?, ?, ?) "
                "ON CONFLICT (user_id) DO NOTHING",
                (uid, name, START_COINS),
            )
        else:
            conn.execute(
                "INSERT OR IGNORE INTO users (user_id, name, coins) VALUES (?, ?, ?)",
                (uid, name, START_COINS),
            )
        cur = conn.execute(
            """
            UPDATE users SET last_daily = ?
            WHERE user_id = ? AND (
                (premium_until > ? AND last_daily <= ?) OR
                (premium_until <= ? AND last_daily <= ?)
            )
            """,
            (
                now, uid, now, now - PREMIUM_DAILY_COOLDOWN,
                now, now - DAILY_COOLDOWN,
            ),
        )
        if cur.rowcount != 1:
            return False
        conn.execute(
            "INSERT INTO cards (user_id, cat_id, obtained_at) VALUES (?, ?, ?)",
            (uid, cat_id, now),
        )
    return True


async def send_daily(msg: Message, uid: int, name: str) -> None:
    u = get_user(uid, name)
    now = int(time.time())
    cat = draw_card()
    if not claim_daily_card(uid, name, now, cat.id):
        u = get_user(uid, name)
        cooldown = PREMIUM_DAILY_COOLDOWN if is_premium(u) else DAILY_COOLDOWN
        left = u["last_daily"] + cooldown - now
        await send_screen(msg,f"⏳ Следующий котик будет через <b>{fmt_time(left)}</b>.", reply_markup=back_keyboard())
        return

    progress_quest(uid, "daily_cat")
    progress_quest(uid, "collection")
    level, xp = add_xp(uid, 15)
    await send_card(msg, cat, f"🎁 <b>Твой котик!</b>\n✨ +15 XP · Уровень {level}\n\n", reply_markup=back_keyboard())


async def send_collection(msg: Message, uid: int, name: str) -> None:
    cards = user_cards(uid)
    if not cards:
        await send_screen(msg,"🃏 <b>Коллекция пока пуста</b>\n\nЗабери котика дня или выполни задание!",
                         reply_markup=back_keyboard())
        return
    counts = {key: sum(1 for c in cards if c.rarity == key) for key in RARITIES}
    lines = [
        f"{c.emoji} <b>{c.name}</b> — {RARITIES[c.rarity]['emoji']} {RARITIES[c.rarity]['name']} · ⚔️{c.attack}"
        for c in cards[:25]
    ]
    text = (
        "🃏 <b>КОЛЛЕКЦИЯ</b>\n"
        f"<i>Всего собрано: {len(cards)} карточек</i>\n\n"
        f"⚔️ Общая сила: <b>{sum(c.attack for c in cards)}</b>\n"
        + "  ".join(f"{RARITIES[k]['emoji']} <b>{counts[k]}</b>" for k in RARITIES)
        + "\n\n<b>ПОСЛЕДНИЕ НАХОДКИ</b>\n"
        + "\n".join(lines)
    )
    if len(cards) > 25:
        text += f"\n\n…и ещё {len(cards) - 25} карточек"
    await send_screen(msg,text, reply_markup=back_keyboard())


async def send_duel(msg: Message, uid: int, name: str) -> None:
    mine = user_cards(uid)
    if not mine:
        await send_screen(msg,"⚔️ Для дуэли сначала получи котика дня.", reply_markup=back_keyboard())
        return
    u = get_user(uid, name)
    now = int(time.time())
    if int(u.get("last_duel", 0)) > now - DUEL_COOLDOWN:
        left = int(u["last_duel"]) + DUEL_COOLDOWN - now
        await send_screen(msg,f"⏳ Следующая дуэль через <b>{fmt_time(left)}</b>.", reply_markup=back_keyboard())
        return
    with closing(db()) as conn, conn:
        cur = conn.execute(
            "UPDATE users SET last_duel = ? WHERE user_id = ? AND last_duel <= ?",
            (now, uid, now - DUEL_COOLDOWN),
        )
        if cur.rowcount != 1:
            await send_screen(msg,"⏳ Дуэль уже использована или ещё перезаряжается.", reply_markup=back_keyboard())
            return
    me = random.choice(mine)
    enemy = draw_card()
    my_score = me.attack * random.uniform(0.8, 1.2)
    enemy_score = enemy.attack * random.uniform(0.8, 1.2)
    if my_score >= enemy_score:
        reward = random.randint(20, 35) + enemy.attack // 8
        latest = get_user(uid, name)
        update_user(uid, coins=latest["coins"] + reward, wins=latest["wins"] + 1)
        progress_quest(uid, "duel")
        level, xp = add_xp(uid, 30)
        result = f"🏆 <b>Победа!</b> +{reward} 💰 · +30 XP"
    else:
        latest = get_user(uid, name)
        update_user(uid, coins=latest["coins"] + 5)
        level, xp = add_xp(uid, 10)
        result = "💥 <b>Поражение.</b> +5 💰 · +10 XP за участие"
    await send_screen(msg,
        "⚔️ <b>ДУЭЛЬ С ДИКИМ КОТОМ</b>\n━━━━━━━━━━━━━━\n"
        f"Твой боец: {me.emoji} <b>{me.name}</b> · ⚔️{me.attack}\n"
        f"Соперник: {enemy.emoji} <b>{enemy.name}</b> · ⚔️{enemy.attack}\n\n"
        f"{result}\n🏅 Уровень: {level} · {xp}/{level * 100} XP\n⏱ Новая дуэль через час.",
        reply_markup=back_keyboard(),
    )


async def send_shop(msg: Message) -> None:
    lines = [
        "🛒 <b>ЛАВКА КОТИКОВ</b>",
        "<i>Выбирай, чем пополнить коллекцию</i>",
        "",
        "💰 <b>ЗА ИГРОВЫЕ МОНЕТЫ</b>",
        "🐾 Стартовый пак — 3 случайные карточки · <b>250 💰</b>",
        "💎 Редкий пак — 3 карточки, минимум редкие · <b>750 💰</b>",
        "",
        "⭐ <b>ЗА TELEGRAM STARS</b>",
    ]
    for p in PACKS.values():
        lines.append(f"{p['title']} — <b>{p['stars']} ⭐</b>\n<i>{p['desc']}</i>")
    lines.append("\n⭐ Premium: ускоренное получение котиков и +50 монет к ежедневному бонусу.")
    await send_screen(msg,"\n".join(lines), reply_markup=shop_keyboard())


async def send_premium_info(msg: Message) -> None:
    await send_screen(msg,
        "⭐ <b>Котопридурки Premium</b>\n\n"
        f"• Котик через каждые {PREMIUM_DAILY_COOLDOWN // 3600} ч вместо 24 ч\n"
        f"• Срок: {PREMIUM_DAYS} дней\n"
        f"• Ежедневный бонус: +150 монет вместо +100\n"
        f"• Стоимость: <b>{PREMIUM_STARS} ⭐ за {PREMIUM_DAYS} дней</b>\n\n"
        "Задания, монеты и все основные игровые режимы остаются доступны бесплатно.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [btn(f"⭐ Купить за {PREMIUM_STARS} Stars", "buy:premium", "success")],
            [btn("🏠 Главное меню", "menu:home", "primary")],
        ]),
    )


async def send_top(msg: Message) -> None:
    players = top_players()
    if not players:
        await send_screen(msg,"🏆 Пока нет игроков.", reply_markup=back_keyboard())
        return
    medals = ["🥇", "🥈", "🥉"]
    lines = [
        f"{medals[i] if i < 3 else f'{i + 1}.'} {p['name']} — {p['wins']} побед"
        for i, p in enumerate(players)
    ]
    await send_screen(msg,"🏆 <b>Топ игроков</b>\n\n" + "\n".join(lines), reply_markup=back_keyboard())


HELP_TEXT = (
    "📜 <b>Команды Котопридурки</b>\n\n"
    "🎁 /daily — котик дня\n"
    "💰 /bonus — ежедневные монеты\n"
    "📋 /quests — ежедневные задания\n"
    "🃏 /collection — твоя коллекция\n"
    "⚔️ /duel — бой с диким котом (раз в час)\n"
    "🛒 /shop — паки за ⭐\n"
    "⭐ /premium — подписка Premium\n"
    "👤 /profile — профиль\n"
    "🏆 /top — топ игроков\n"
    "📄 /terms — пользовательское соглашение\n"
    "❓ /help — эта справка"
)


# ============================================================
#  КОМАНДЫ
# ============================================================
TERMS_TEXT = (
    "📄 <b>Пользовательское соглашение Котопридурки</b>\n"
    "Дата вступления в силу: 24.12.2026\n\n"
    "<b>1. Общие положения</b>\n"
    "Используя бота, ты соглашаешься с этими условиями. Если не согласен, прекрати пользоваться ботом.\n\n"
    "<b>2. Игровые предметы</b>\n"
    "Котики, карточки, монеты и статистика — виртуальные предметы внутри игры. У них нет денежной стоимости, "
    "их нельзя обменять на деньги или передать как валюту.\n\n"
    "<b>3. Платные услуги</b>\n"
    "Паки и подписка Premium оплачиваются в Telegram Stars через систему оплаты Telegram. "
    "Premium действует указанный срок и продлевается только новой покупкой. "
    "Возврат Stars регулируется правилами Telegram.\n\n"
    "<b>4. Правила поведения</b>\n"
    "Запрещено использовать ошибки бота, автоматизировать игру, оскорблять других игроков "
    "и выдавать себя за администрацию.\n\n"
    "<b>5. Персональные данные</b>\n"
    "Бот сохраняет Telegram ID, имя в профиле и игровую статистику, чтобы работала игра.\n\n"
    "<b>6. Изменения</b>\n"
    "Условия и игровой баланс могут меняться. Актуальная версия доступна по команде /terms.\n\n"
    f"<b>7. Поддержка</b>\n{SUPPORT_CONTACT}"
)


@router.message(Command("terms"))
async def cmd_terms(m: Message) -> None:
    await send_screen(m,TERMS_TEXT, reply_markup=back_keyboard())


@router.message(CommandStart())
async def cmd_start(m: Message, command: CommandObject) -> None:
    if command.args == "daily":
        await send_daily(m, m.from_user.id, m.from_user.full_name)
        return
    u = get_user(m.from_user.id, m.from_user.full_name)
    current_event = active_seasonal_event()
    event_notice = f"\n\n🎉 Сейчас проходит: <b>{current_event['title']}</b>! Загляни в «Сезонные события» за подарком." if current_event else ""
    await send_screen(m,
        "🐾 <b>КОТОПРИДУРКИ</b>\n"
        "<i>Твоя коллекция. Твои правила. Твои коты.</i>\n\n"
        "Собирай необычных котиков, прокачивай уровень, "
        "выполняй задания и сражайся за награды.\n\n"
        f"💰 Твой баланс: <b>{u['coins']}</b> монет."
        + event_notice
        + "\n\n<b>С чего начнём?</b>\n"
        "🎁 Забери ежедневную карточку\n"
        "📋 Проверь задания\n"
        "🃏 Загляни в коллекцию\n\n"
        "📄 <i>Правила игры: /terms</i>",
        reply_markup=main_menu(),
    )


@router.message(Command("event"))
async def cmd_event(m: Message) -> None:
    await send_event_info(m, m.from_user.id, m.from_user.full_name)


@router.callback_query(F.data == "event:claim")
async def on_event_claim(cb: CallbackQuery) -> None:
    event = active_seasonal_event()
    if not event:
        await cb.answer("Сейчас сезонных событий нет.", show_alert=True)
        return
    uid, name = cb.from_user.id, cb.from_user.full_name
    get_user(uid, name)
    cat = draw_card("rare")
    now = int(time.time())
    with closing(db()) as conn, conn:
        cur = conn.execute(
            "INSERT INTO event_claims (user_id, event_id, claimed_at) VALUES (?, ?, ?) ON CONFLICT (user_id, event_id) DO NOTHING",
            (uid, event["id"], now),
        )
        if cur.rowcount != 1:
            await cb.answer("Ты уже забрал награду этого события! 🎁", show_alert=True)
            return
        conn.execute("UPDATE users SET coins = coins + ? WHERE user_id = ?", (event["coins"], uid))
        conn.execute("INSERT INTO cards (user_id, cat_id, obtained_at) VALUES (?, ?, ?)", (uid, cat.id, now))
    await cb.answer("Награда получена! 🎉")
    progress_quest(uid, "collection")
    add_xp(uid, 10)
    await cb.message.answer(
        f"{event['title']} — <b>подарок получен!</b>\n\n"
        f"💰 +{event['coins']} монет\n"
        f"🃏 Бонусная карточка: <b>{cat.name}</b> ({RARITIES[cat.rarity]['name']})"
    )
    await send_card(cb.message, cat, reply_markup=back_keyboard())


@router.message(Command("help"))
async def cmd_help(m: Message) -> None:
    await send_screen(m,HELP_TEXT, reply_markup=back_keyboard())


@router.message(Command("daily"))
async def cmd_daily(m: Message) -> None:
    if m.chat.type != "private":
        # В группе выдать карточку нельзя: даём ссылку, которая откроет личку и заберёт бонус
        me = await m.bot.get_me()
        await m.reply(
            "🎁 <b>Котик дня</b> забирается в личке с ботом.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[
                    InlineKeyboardButton(
                        text="🎁 Получить бонус",
                        url=f"https://t.me/{me.username}?start=daily",
                        style="primary",
                    )
                ]]
            ),
        )
        return
    await send_daily(m, m.from_user.id, m.from_user.full_name)


@router.message(Command("bonus"))
async def cmd_bonus(m: Message) -> None:
    await send_coin_daily(m, m.from_user.id, m.from_user.full_name)


@router.message(Command("quests"))
async def cmd_quests(m: Message) -> None:
    await send_quests(m, m.from_user.id)


@router.message(Command("collection"))
async def cmd_collection(m: Message) -> None:
    await send_collection(m, m.from_user.id, m.from_user.full_name)


@router.message(Command("duel"))
async def cmd_duel(m: Message) -> None:
    await send_duel(m, m.from_user.id, m.from_user.full_name)


@router.message(Command("shop"))
async def cmd_shop(m: Message) -> None:
    await send_shop(m)


@router.message(Command("premium"))
async def cmd_premium(m: Message) -> None:
    await send_premium_info(m)


@router.message(Command("profile"))
async def cmd_profile(m: Message) -> None:
    await send_profile(m, m.from_user.id, m.from_user.full_name)


@router.message(Command("top"))
async def cmd_top(m: Message) -> None:
    await send_top(m)


# ============================================================
#  КНОПКИ МЕНЮ
# ============================================================
@router.callback_query(F.data.startswith("menu:"))
async def on_menu(cb: CallbackQuery) -> None:
    action = cb.data.split(":", 1)[1]
    uid, name = cb.from_user.id, cb.from_user.full_name
    await cb.answer()
    msg = cb.message

    if action == "daily":
        await send_daily(msg, uid, name)
    elif action == "collection":
        await send_collection(msg, uid, name)
    elif action == "duel":
        await send_duel(msg, uid, name)
    elif action == "shop":
        await send_shop(msg)
    elif action == "premium":
        await send_premium_info(msg)
    elif action == "profile":
        await send_profile(msg, uid, name)
    elif action == "top":
        await send_top(msg)
    elif action == "help":
        await send_screen(msg,HELP_TEXT, reply_markup=back_keyboard())
    elif action == "terms":
        await send_screen(msg,TERMS_TEXT, reply_markup=back_keyboard())
    elif action == "events":
        await send_event_info(msg, uid, name)
    elif action == "bonus":
        await send_coin_daily(msg, uid, name)
    elif action == "quests":
        await send_quests(msg, uid)
    elif action == "home":
        u = get_user(uid, name)
        await send_screen(msg,
            "🐾 <b>КОТОПРИДУРКИ</b>\n━━━━━━━━━━━━━━\n"
            f"💰 Баланс: <b>{u['coins']}</b> · 🏅 Уровень: <b>{u['level']}</b>\n"
            "Собирай котиков, выполняй задания и развивай коллекцию!",
            reply_markup=main_menu(),
        )


@router.callback_query(F.data.startswith("quest:claim:"))
async def on_quest_claim(cb: CallbackQuery) -> None:
    quest_id = cb.data.rsplit(":", 1)[-1]
    reward = claim_quest_reward(cb.from_user.id, quest_id)
    if not reward:
        await cb.answer("Задание ещё не выполнено или награда уже получена.", show_alert=True)
        return
    await cb.answer(f"+{reward} монет! 🎉")
    await send_quests(cb.message, cb.from_user.id)


# ============================================================
#  ОПЛАТА (Telegram Stars)
# ============================================================
@router.callback_query(F.data.startswith("buy:"))
async def on_buy(cb: CallbackQuery) -> None:
    key = cb.data.split(":", 1)[1]

    if key.startswith("coins_") and key in COIN_PACKS:
        pack = COIN_PACKS[key]
        uid = cb.from_user.id
        get_user(uid, cb.from_user.full_name)
        with closing(db()) as conn, conn:
            cur = conn.execute(
                "UPDATE users SET coins = coins - ? WHERE user_id = ? AND coins >= ?",
                (pack["cost"], uid, pack["cost"]),
            )
            if cur.rowcount != 1:
                await cb.answer(f"Не хватает монет. Нужно {pack['cost']} 💰.", show_alert=True)
                return
            cats = [draw_card(pack["min"]) for _ in range(pack["count"])]
            now = int(time.time())
            conn.executemany(
                "INSERT INTO cards (user_id, cat_id, obtained_at) VALUES (?, ?, ?)",
                [(uid, cat.id, now) for cat in cats],
            )
        progress_quest(uid, "collection", len(cats))
        add_xp(uid, 10)
        await cb.answer("Пак куплен! 🐾")
        await cb.message.answer(f"🎉 <b>{pack['title']} открыт!</b>\nПотрачено: {pack['cost']} 💰 · +10 XP")
        for cat in cats:
            await send_card(cb.message, cat)
        return

    if key == "premium":
        title = "⭐ Котопридурки Premium"
        desc = f"Premium на {PREMIUM_DAYS} дней: котик каждые {PREMIUM_DAILY_COOLDOWN // 3600} ч"
        stars = PREMIUM_STARS
        payload = f"premium:{cb.from_user.id}"
    elif key in PACKS:
        p = PACKS[key]
        title, desc, stars = p["title"], p["desc"], p["stars"]
        payload = f"pack:{key}:{cb.from_user.id}"
    else:
        await cb.answer("Такого товара нет", show_alert=True)
        return

    await cb.answer()
    await cb.message.answer_invoice(
        title=title,
        description=desc,
        payload=payload,
        currency=CURRENCY,
        prices=[LabeledPrice(label=title, amount=stars)],
        provider_token="",  # для Stars провайдер не нужен
    )


def resolve_invoice(payload: str, uid: int) -> dict | None:
    """Validates the product and binds an invoice to the Telegram user who created it."""
    parts = payload.split(":")
    if len(parts) == 2 and parts[0] == "premium":
        owner_id = parts[1]
        product = {"kind": "premium", "stars": PREMIUM_STARS}
    elif len(parts) == 3 and parts[0] == "pack" and parts[1] in PACKS:
        owner_id = parts[2]
        product = {"kind": "pack", "key": parts[1], "stars": PACKS[parts[1]]["stars"]}
    else:
        return None

    if not owner_id.isdigit() or int(owner_id) != uid:
        return None
    return product


def apply_successful_payment(
    uid: int,
    name: str,
    payload: str,
    charge_id: str,
    total_amount: int,
    currency: str,
) -> tuple[str, list[Cat]]:
    """Atomically records a Telegram Stars charge and grants its product once."""
    product = resolve_invoice(payload, uid)
    if product is None or currency != CURRENCY or total_amount != product["stars"]:
        return "invalid", []

    now = int(time.time())
    cats: list[Cat] = []
    with closing(db()) as conn, conn:
        if DATABASE_URL:
            conn.execute(
                "INSERT INTO users (user_id, name, coins) VALUES (?, ?, ?) "
                "ON CONFLICT (user_id) DO NOTHING",
                (uid, name, START_COINS),
            )
        else:
            conn.execute(
                "INSERT OR IGNORE INTO users (user_id, name, coins) VALUES (?, ?, ?)",
                (uid, name, START_COINS),
            )

        cur = conn.execute(
            """
            INSERT INTO processed_payments
                (charge_id, user_id, payload, total_amount, currency, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (charge_id) DO NOTHING
            """,
            (charge_id, uid, payload, total_amount, currency, now),
        )
        if cur.rowcount != 1:
            return "duplicate", []

        if product["kind"] == "premium":
            row = conn.execute(
                "SELECT premium_until FROM users WHERE user_id = ?", (uid,)
            ).fetchone()
            premium_until = max(int(row["premium_until"]), now) + PREMIUM_DAYS * 86400
            conn.execute(
                "UPDATE users SET name = ?, premium_until = ? WHERE user_id = ?",
                (name, premium_until, uid),
            )
        else:
            pack = PACKS[product["key"]]
            cats = [draw_card(pack["min"]) for _ in range(pack["count"])]
            conn.executemany(
                "INSERT INTO cards (user_id, cat_id, obtained_at) VALUES (?, ?, ?)",
                [(uid, cat.id, now) for cat in cats],
            )

    if cats:
        progress_quest(uid, "collection", len(cats))
        add_xp(uid, len(cats) * 5)
    return "applied", cats


@router.pre_checkout_query()
async def on_pre_checkout(q: PreCheckoutQuery) -> None:
    product = resolve_invoice(q.invoice_payload, q.from_user.id)
    if product is None or q.currency != CURRENCY or q.total_amount != product["stars"]:
        await q.answer(
            ok=False,
            error_message="Счёт недействителен или предназначен другому пользователю.",
        )
        return
    await q.answer(ok=True)


@router.message(F.successful_payment)
async def on_paid(m: Message) -> None:
    payment = m.successful_payment
    uid, name = m.from_user.id, m.from_user.full_name
    payload = payment.invoice_payload
    charge_id = payment.telegram_payment_charge_id
    log.info("Оплата получена: user=%s charge=%s", uid, charge_id)

    status, cats = apply_successful_payment(
        uid=uid,
        name=name,
        payload=payload,
        charge_id=charge_id,
        total_amount=payment.total_amount,
        currency=payment.currency,
    )
    if status == "invalid":
        log.error("Отклонён платёж с неверными параметрами: user=%s charge=%s", uid, charge_id)
        await m.answer("Не удалось проверить платёж. Напиши в поддержку: " + SUPPORT_CONTACT)
        return
    if status == "duplicate":
        log.warning("Повторная доставка платежа проигнорирована: charge=%s", charge_id)
        return

    product = resolve_invoice(payload, uid)
    if product and product["kind"] == "premium":
        await m.answer(f"⭐ <b>Premium активирован</b> на {PREMIUM_DAYS} дней! Спасибо за поддержку 🐾")
        return

    await m.answer("🎉 <b>Пак открыт!</b>")
    for cat in cats:
        await send_card(m, cat)


# ============================================================
#  ЗАПУСК
# ============================================================
# ============================================================
#  КАСТОМНЫЕ КОТИКИ (добавляет админ через /addcat)
# ============================================================
CUSTOM_ID_OFFSET = 1000  # id добавленных котиков = 1000 + id записи в БД


def load_custom_cats() -> list[Cat]:
    with closing(db()) as conn:
        rows = conn.execute("SELECT * FROM custom_cats ORDER BY id").fetchall()
    return [
        Cat(CUSTOM_ID_OFFSET + r["id"], r["name"], r["emoji"],
            r["rarity"], r["attack"], r["file_id"])
        for r in rows
    ]


def add_custom_cat(name: str, emoji: str, rarity: str, attack: int, file_id) -> int:
    with closing(db()) as conn, conn:
        if DATABASE_URL:
            cur = conn.execute(
                "INSERT INTO custom_cats (name, emoji, rarity, attack, file_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?) RETURNING id",
                (name, emoji, rarity, attack, file_id, int(time.time())),
            )
            return CUSTOM_ID_OFFSET + cur.fetchone()["id"]
        cur = conn.execute(
            "INSERT INTO custom_cats (name, emoji, rarity, attack, file_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (name, emoji, rarity, attack, file_id, int(time.time())),
        )
        return CUSTOM_ID_OFFSET + cur.lastrowid


def delete_custom_cat(cat_id: int) -> bool:
    with closing(db()) as conn, conn:
        cur = conn.execute(
            "DELETE FROM custom_cats WHERE id = ?", (cat_id - CUSTOM_ID_OFFSET,)
        )
        return cur.rowcount > 0


async def send_card(msg: Message, cat: Cat, header: str = "", reply_markup=None) -> None:
    """Sends cached media, otherwise lets Telegram fetch the licensed source URL."""
    text = header + render_card(cat)
    if cat.file_id:
        await msg.answer_photo(photo=cat.file_id, caption=text, reply_markup=reply_markup)
        return
    source = MEME_IMAGE_SOURCES.get(cat.id)
    if not source:
        await msg.answer(text, reply_markup=reply_markup)
        return

    with closing(db()) as conn:
        media_row = conn.execute(
            "SELECT image_data, file_id FROM card_media WHERE cat_id = ?", (cat.id,)
        ).fetchone()

    if media_row and media_row["file_id"]:
        await msg.answer_photo(photo=media_row["file_id"], caption=text, reply_markup=reply_markup)
        return

    if media_row and media_row["image_data"]:
        sent = await msg.answer_photo(
            photo=BufferedInputFile(bytes(media_row["image_data"]), filename=f"cat_{cat.id}.jpg"),
            caption=text, reply_markup=reply_markup,
        )
    else:
        # Render's outbound requests to Wikimedia are rejected (403). Passing the
        # original, attributed HTTPS URL to Telegram makes Telegram's media servers
        # fetch it instead of the Render instance. Telegram file_id is then cached
        # permanently in the database, so later drops do not depend on Wikimedia.
        try:
            sent = await msg.answer_photo(
                photo=source["url"], caption=text, reply_markup=reply_markup
            )
        except Exception as exc:
            log.warning("Telegram could not fetch source image for card %s: %s", cat.id, exc)
            await msg.answer(text + "\\n\\n<i>Фото временно недоступно; карточка сохранена.</i>",
                             reply_markup=reply_markup)
            return

    try:
        file_id = sent.photo[-1].file_id
        with closing(db()) as conn, conn:
            conn.execute(
                "INSERT INTO card_media (cat_id, image_data, file_id, downloaded_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (cat_id) DO UPDATE SET file_id = EXCLUDED.file_id, downloaded_at = EXCLUDED.downloaded_at",
                (cat.id, b"", file_id, int(time.time())),
            )
    except Exception as exc:
        log.warning("Could not persist Telegram file_id for card %s: %s", cat.id, exc)


# ============================================================
#  АДМИН-КОМАНДЫ
# ============================================================
@router.message(Command("admin"))
async def cmd_admin(m: Message) -> None:
    if not is_admin(m.from_user.id):
        return
    lines = [
        "🛡 <b>ПАНЕЛЬ АДМИНИСТРАТОРА</b>", "",
        "/admins — список команды", "/adminstats — статистика",
        "/cleanup — безопасная очистка", "/cathelp — управление котиками",
    ]
    if is_owner(m.from_user.id):
        lines.extend(["", "👑 <b>Команды владельца</b>",
                      "/adminadd ID — выдать права", "/adminremove ID — снять права"])
    await m.answer("\n".join(lines))


@router.message(Command("admins"))
async def cmd_admins(m: Message) -> None:
    if not is_admin(m.from_user.id):
        return
    with closing(db()) as conn:
        rows = conn.execute("SELECT user_id, role FROM bot_admins ORDER BY role, user_id").fetchall()
    lines = [("👑 Владелец" if row["role"] == "owner" else "🛡 Администратор")
             + " · <code>" + str(row["user_id"]) + "</code>" for row in rows]
    await m.answer("👥 <b>Команда управления</b>\n\n" + "\n".join(lines))


@router.message(Command("adminadd"))
async def cmd_admin_add(m: Message, command: CommandObject) -> None:
    if not is_owner(m.from_user.id):
        return
    raw = (command.args or "").strip()
    if not raw.isdigit() or int(raw) <= 0:
        await m.answer("Использование: <code>/adminadd TELEGRAM_ID</code>")
        return
    target = int(raw)
    if add_admin_user(target, m.from_user.id):
        await m.answer(f"✅ <code>{target}</code> получил права администратора.")
    else:
        await m.answer("ℹ️ Пользователь уже администратор или является владельцем.")


@router.message(Command("adminremove"))
async def cmd_admin_remove(m: Message, command: CommandObject) -> None:
    if not is_owner(m.from_user.id):
        return
    raw = (command.args or "").strip()
    if not raw.isdigit() or int(raw) <= 0:
        await m.answer("Использование: <code>/adminremove TELEGRAM_ID</code>")
        return
    target = int(raw)
    if remove_admin_user(target):
        await m.answer(f"✅ Права администратора сняты с <code>{target}</code>.")
    else:
        await m.answer("ℹ️ Администратор не найден; права владельца снять нельзя.")


@router.message(Command("cleanup"))
async def cmd_cleanup(m: Message) -> None:
    if not is_admin(m.from_user.id):
        return
    stats = await asyncio.to_thread(run_maintenance)
    await m.answer(
        "🧹 <b>Обслуживание завершено</b>\n\n"
        f"Удалено старых записей заданий: <b>{stats['old_quest_rows_removed']}</b>\n"
        f"Вытеснено файлового кэша: <b>{stats['media_blobs_evicted']}</b>\n"
        f"Кэш: <b>{stats['media_cache_items']}/{MEDIA_CACHE_MAX_ITEMS}</b> файлов, "
        f"<b>{stats['media_cache_bytes'] / 1024 / 1024:.1f}/32 МБ</b>\n\n"
        "Игроки, коллекции, монеты, уровни, Premium и платежи не затрагивались."
    )


@router.message(Command("adminstats"))
async def cmd_admin_stats(m: Message) -> None:
    if not is_admin(m.from_user.id):
        return
    with closing(db()) as conn:
        counts = {}
        for table in ("users", "cards", "processed_payments", "event_claims", "quest_progress", "custom_cats"):
            counts[table] = int(conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"])
        media = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(LENGTH(image_data)), 0) AS bytes "
            "FROM card_media WHERE image_data IS NOT NULL AND LENGTH(image_data) > 0"
        ).fetchone()
    await m.answer(
        "📊 <b>СОСТОЯНИЕ ИГРЫ</b>\n\n"
        f"👥 Игроков: <b>{counts['users']}</b>\n"
        f"🃏 Карточек: <b>{counts['cards']}</b>\n"
        f"💳 Платежей: <b>{counts['processed_payments']}</b>\n"
        f"🎉 Наград событий: <b>{counts['event_claims']}</b>\n"
        f"📋 Записей заданий: <b>{counts['quest_progress']}</b>\n"
        f"🐱 Авторских котиков: <b>{counts['custom_cats']}</b>\n"
        f"🖼 Кэш изображений: <b>{media['n']} файлов · {int(media['bytes']) / 1024 / 1024:.1f} МБ</b>"
    )


CAT_HELP = (
    "🛠 <b>Как добавить котика</b>\n\n"
    "Отправь боту <b>фото с подписью</b> (или текст без фото):\n"
    "<code>/addcat name=Мадам Пушинка | rarity=epic | attack=30 | emoji=😻</code>\n\n"
    "<b>Поля:</b>\n"
    "• <code>name</code> — имя, обязательно, до 40 символов\n"
    "• <code>rarity</code> — common / rare / epic / legendary (по умолчанию common)\n"
    "• <code>attack</code> — атака 1–100. Если не указать, выберется случайно в диапазоне редкости\n"
    "• <code>emoji</code> — эмодзи для карточки без фото (по умолчанию 🐱)\n\n"
    "<b>Диапазоны атаки по умолчанию:</b>\n"
    "common 5–13 · rare 14–24 · epic 26–38 · legendary 45–62\n\n"
    "<b>Удалить:</b> <code>/delcat ID</code> (id показывается после добавления, удалять можно только id от 1000)"
)


def is_owner(uid: int) -> bool:
    if uid == OWNER_ID:
        return True
    with closing(db()) as conn:
        row = conn.execute("SELECT role FROM bot_admins WHERE user_id = ?", (uid,)).fetchone()
    return bool(row and row["role"] == "owner")


def is_admin(uid: int) -> bool:
    if uid == OWNER_ID:
        return True
    with closing(db()) as conn:
        row = conn.execute("SELECT 1 FROM bot_admins WHERE user_id = ?", (uid,)).fetchone()
    return row is not None


def add_admin_user(uid: int, added_by: int) -> bool:
    if uid == OWNER_ID:
        return False
    with closing(db()) as conn, conn:
        cur = conn.execute(
            "INSERT INTO bot_admins (user_id, role, added_at, added_by) VALUES (?, 'admin', ?, ?) "
            "ON CONFLICT (user_id) DO NOTHING",
            (uid, int(time.time()), added_by),
        )
    return cur.rowcount == 1


def remove_admin_user(uid: int) -> bool:
    if uid == OWNER_ID:
        return False
    with closing(db()) as conn, conn:
        cur = conn.execute("DELETE FROM bot_admins WHERE user_id = ? AND role = 'admin'", (uid,))
    return cur.rowcount == 1


def parse_cat_fields(args: str) -> dict:
    """Разбирает 'name=... | rarity=... | attack=...' (разделители: | или перенос строки)."""
    fields = {}
    for part in re.split(r"[|\n]", args or ""):
        if "=" in part:
            key, value = part.split("=", 1)
            fields[key.strip().lower()] = value.strip()
    return fields


@router.message(Command("cathelp"))
async def cmd_cathelp(m: Message) -> None:
    if not is_admin(m.from_user.id):
        return
    await m.answer(CAT_HELP)


@router.message(Command("addcat"))
async def cmd_addcat(m: Message, command: CommandObject) -> None:
    if not is_admin(m.from_user.id):
        return

    f = parse_cat_fields(command.args)

    name = f.get("name", "")
    if not name or len(name) > 40:
        await m.answer("❌ Нужно поле <code>name</code> (до 40 символов). Подробно: /cathelp")
        return

    rarity = f.get("rarity", "common").lower()
    if rarity not in RARITIES:
        await m.answer("❌ <code>rarity</code>: common / rare / epic / legendary")
        return

    lo, hi = ATTACK_RANGE[rarity]
    if "attack" in f:
        try:
            attack = int(f["attack"])
        except ValueError:
            await m.answer("❌ <code>attack</code> должен быть целым числом от 1 до 100")
            return
        if not 1 <= attack <= 100:
            await m.answer("❌ <code>attack</code> должен быть от 1 до 100")
            return
    else:
        attack = random.randint(lo, hi)

    emoji = f.get("emoji", "🐱")
    file_id = m.photo[-1].file_id if m.photo else None

    cat_id = add_custom_cat(name, emoji, rarity, attack, file_id)
    refresh_catalog()
    start_media_preload(m.bot)

    await send_card(m, CAT_BY_ID[cat_id], header=f"✅ <b>Котик добавлен</b> (id {cat_id})\n\n")


@router.message(Command("delcat"))
async def cmd_delcat(m: Message, command: CommandObject) -> None:
    if not is_admin(m.from_user.id):
        return
    try:
        cat_id = int((command.args or "").strip())
    except ValueError:
        await m.answer("Использование: <code>/delcat ID</code>")
        return
    if cat_id < CUSTOM_ID_OFFSET:
        await m.answer("❌ Удалять можно только котиков, добавленных через /addcat (id от 1000).")
        return
    ok = delete_custom_cat(cat_id)
    refresh_catalog()
    await m.answer("🗑 Котик удалён." if ok else "Котик с таким id не найден.")


def active_seasonal_event():
    """Global holiday schedule; activates automatically by UTC date."""
    today = datetime.now(timezone.utc).date()
    year = today.year
    if (today.month, today.day) >= (12, 20) or (today.month, today.day) <= (1, 7):
        season_start_year = year if today.month == 12 else year - 1
        return {"id": f"newyear_{season_start_year}_{season_start_year + 1}", "title": "🎄 Новый год",
                "description": "Зимний праздник котиков, подарков и сюрпризов!",
                "coins": 300, "dates": "20 декабря — 7 января"}
    if datetime(year, 10, 20, tzinfo=timezone.utc).date() <= today <= datetime(year, 11, 2, tzinfo=timezone.utc).date():
        return {"id": f"halloween_{year}", "title": "🎃 Хеллоуин",
                "description": "Жутковатый сезон котиков, тыкв и хэллоуинских сюрпризов!",
                "coins": 250, "dates": "20 октября — 2 ноября"}
    return None


def has_claimed_event(uid: int, event_id: str) -> bool:
    with closing(db()) as conn:
        row = conn.execute("SELECT 1 FROM event_claims WHERE user_id = ? AND event_id = ?", (uid, event_id)).fetchone()
    return row is not None


async def send_event_info(msg: Message, uid: int, name: str) -> None:
    event = active_seasonal_event()
    if not event:
        await send_screen(msg,"🎉 <b>Сезонные события</b>\n\nСейчас между праздниками. "
                         "🎃 Хеллоуин включается 20 октября, 🎄 Новый год — 20 декабря.",
                         reply_markup=back_keyboard())
        return
    get_user(uid, name)
    claimed = has_claimed_event(uid, event["id"])
    body = (f"{event['title']} <b>— сезонное событие!</b>\n\n{event['description']}\n"
            f"📅 Период: {event['dates']}\n\n"
            f"🎁 Награда: <b>{event['coins']} монет</b> + карточка редкости не ниже редкой.\n\n"
            + ("✅ Награда уже получена." if claimed else "Нажми кнопку ниже, чтобы забрать подарок!"))
    rows = []
    if not claimed:
        rows.append([btn("🎁 Забрать праздничную награду", "event:claim", "success")])
    rows.append([btn("🏠 Главное меню", "menu:home", "primary")])
    await send_screen(msg,body, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


async def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("❌ Укажи токен: export BOT_TOKEN=...")

    init_db()
    refresh_catalog()
    start_maintenance()

    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    start_media_preload(bot)
    dp = Dispatcher()
    dp.include_router(router)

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
    await bot.set_my_short_description(short_description=SHORT_DESCRIPTION)
    await bot.set_my_description(description=DESCRIPTION)

    event = active_seasonal_event()
    log.info("Seasonal event active: %s", event["id"] if event else "none")
    log.info("Котопридурки запущен 🐾")
    await dp.start_polling(bot)


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())