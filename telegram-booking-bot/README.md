# Lumi Nails — Telegram booking bot (portfolio demo)

A Telegram bot that lets salon clients book an appointment in a few taps, with no phone calls.
The salon is fictional; the code is real and covered by tests.

## Features
- Booking flow: **service → day → free time → phone** (via "Share my number" button or typed)
- Taken time slots are hidden automatically; double booking is impossible (DB constraint)
- "My bookings" with self-cancellation
- Instant admin notifications for new bookings and cancellations
- `/today` — admin report of today's bookings
- Prices and address screens
- Pure Python standard library + SQLite — no paid services, runs on any small server

## Run
1. Create a bot with @BotFather and copy the token.
2. Find your Telegram user id (e.g. via @userinfobot) — this will be the admin.
3. Start:
   ```bash
   export BOT_TOKEN="123456:ABC..."
   export ADMIN_CHAT_ID="123456789"
   python bot.py
   ```
Python 3.9+ is required. Bookings are stored in `bookings.db` (change with `DB_PATH`).

## Customise
Edit the top of `bot.py`: `SALON_NAME`, `ADDRESS`, `SERVICES` (name, price, minutes), `WORK_SLOTS`, `DAYS_AHEAD`.

## Tests
```bash
python -m unittest -v test_bot
```
The tests run the full conversation against a fake Telegram API (no network needed).
