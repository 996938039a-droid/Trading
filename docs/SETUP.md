# Turning on the dashboard, phone alerts and schedules

Run these in the project folder. You only need to do each once.

## Dashboard on this computer
1. In `web/app`: `npm install`, then `npm run build`.
2. `uv run tr publish`, then `uv run tr web`, and open http://127.0.0.1:8765.

## Online dashboard (phone)
The Supabase project `trading` already has its tables and access rules.
1. Supabase dashboard > project `trading` > Authentication > Users > **Add user** (your email and a new password,
   "auto confirm" on). Then in Authentication > Sign In / Providers turn **Allow new users to sign up** off.
2. Make that user the owner: SQL Editor, run `insert into public.app_owner select id from auth.users;`
3. Project Settings > API keys: copy the project URL and the **secret** key into `.env`
   (see `.env.example`). The secret key stays on this computer only.
4. `uv run tr publish` sends the data online.
5. The web app needs the URL and the **publishable** key in `web/app/.env.local` before `npm run build`, then the
   `web/app/dist` folder is uploaded to a host (only after you approve it).

## Phone alerts (Telegram)
1. In Telegram, message @BotFather, send `/newbot`, and copy the token into `.env` as `TELEGRAM_BOT_TOKEN`.
2. Send your new bot any message, run `uv run tr telegram-id`, and put the number in `.env` as `TELEGRAM_CHAT_ID`.
3. Send `/pause` or `/resume` to the bot to use the kill switch; it is read at the next run.

## Schedules (Windows)
`powershell -ExecutionPolicy Bypass -File scripts\setup-morning-task.ps1` creates the morning, intraday and weekly
tasks. You still sign in with `kite auth login` each weekday between about 06:05 and 08:30.
