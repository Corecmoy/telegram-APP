# Котопридурки 🐾

Карточная Telegram-игра на Python и aiogram 3. Игроки собирают котиков, выполняют ежедневные задания, получают монеты и опыт, повышают уровни, сражаются в PvE-дуэлях и открывают паки за игровую валюту или Telegram Stars.

## Локальный запуск

1. Установите зависимости: `pip install -r requirements.txt`.
2. Задайте `BOT_TOKEN` (токен от [@BotFather](https://t.me/BotFather)).
3. Необязательно: `ADMIN_IDS`, `SUPPORT_CONTACT`, `DB_PATH`.
4. Запустите polling-режим: `python bot.py`.

Без `DATABASE_URL` локально используется SQLite-файл `catcards.db`.

## Vercel: webhook-режим

Для Vercel используется `app.py` (FastAPI). Бот не опрашивает Telegram постоянно: Telegram отправляет каждое обновление на endpoint `/webhook`, а Vercel запускает функцию по входящему HTTP-запросу.

Для production задайте переменные окружения:

- `BOT_TOKEN` — токен от BotFather.
- `DATABASE_URL` — строка подключения Neon Postgres.
- `WEBHOOK_SECRET` — секрет проверки входящих webhook-запросов Telegram.
- `SETUP_SECRET` — отдельный секрет для однократной регистрации webhook.
- `WEBHOOK_URL` — стабильный production URL проекта, например `https://<project>.vercel.app`.

После деплоя и добавления `BOT_TOKEN` откройте один раз `https://<project>.vercel.app/setup?key=<SETUP_SECRET>`. Endpoint зарегистрирует webhook в Telegram и установит команды бота. Не публикуйте ссылку с ключом.

Игровые данные хранятся в Neon Postgres, поэтому не зависят от временной файловой системы Vercel. При отсутствии `DATABASE_URL` локальный режим продолжает использовать SQLite.

## Команды

Пользовательские: `/start`, `/daily`, `/bonus`, `/quests`, `/collection`, `/duel`, `/shop`, `/premium`, `/profile`, `/top`, `/event`, `/terms`, `/help`.

## Игровой цикл и экономика

- Бесплатный ежедневный котик и отдельный ежедневный бонус в 100 монет.
- Три ежедневных задания: котик дня, победы в дуэлях и сбор карточек.
- Опыт и уровни: котик дня даёт 15 XP, дуэль — до 30 XP, награда за задание — 25 XP.
- PvE-дуэль доступна раз в час; победа даёт монеты и опыт, поражение — небольшую награду за участие.
- Два пака доступны за монеты: 3 случайные карточки за 250 монет или 3 карточки минимум редкой редкости за 750 монет.
- Платные паки и Premium приобретаются за Telegram Stars. Premium ускоряет получение котиков и увеличивает ежедневный бонус до 150 монет.
- Основной игровой цикл и коллекционирование доступны без оплаты. Premium не блокирует бесплатные режимы.

Администраторские: `/cathelp`, `/addcat`, `/delcat`.

## Render: production webhook

Котопридурки can run as a Render Web Service using the existing FastAPI app.

- Runtime: Python
- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn app:app --host 0.0.0.0 --port $PORT`
- Health check: `/health`
- Required environment variables: `BOT_TOKEN`, `DATABASE_URL`, `WEBHOOK_SECRET`, `SETUP_SECRET`, `WEBHOOK_URL`.
- Optional: `ADMIN_IDS` (comma-separated Telegram numeric user IDs), `SUPPORT_CONTACT`.

After the service is live and all required variables are configured, open `/setup?key=<SETUP_SECRET>` once to register the Telegram webhook. Keep the setup URL private. Use a persistent PostgreSQL database for production; do not rely on the service filesystem for game data.
