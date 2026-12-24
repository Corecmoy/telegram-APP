# CatCards on Supabase

The Telegram bot runs as the `catcards-webhook` Supabase Edge Function. Its game data is stored in PostgreSQL tables `users`, `cards`, and `custom_cats`.

## Required Edge Function secrets

In Supabase Dashboard → Edge Functions → Secrets, add:

- `BOT_TOKEN`: token from BotFather (do not commit it to GitHub or send it in chat).
- `WEBHOOK_SECRET`: a private random string of 32–64 characters using letters, digits, underscores, or hyphens.
- `ADMIN_IDS`: `5900403737` (optional; this is the current default).
- `SUPPORT_CONTACT`: support handle (optional).

Supabase automatically provides `SUPABASE_URL` and `SUPABASE_SECRET_KEYS` to Edge Functions. Do not copy secret keys into source files.

## Register Telegram webhook

After saving the secrets, open:

`https://gmopxxxhnhnnidahkxpe.supabase.co/functions/v1/catcards-webhook?setup=1`

Enter the same `WEBHOOK_SECRET` and press **Зарегистрировать webhook**. The function registers its own endpoint with Telegram and sets the bot command list.

## Notes

The Python/aiogram source remains in `bot.py` as the original reference. The deployed Edge Function is the TypeScript webhook port. Verify the bot with `/start`, `/daily`, `/collection`, `/duel`, `/shop`, and Telegram Stars test purchases before treating it as production-ready.
