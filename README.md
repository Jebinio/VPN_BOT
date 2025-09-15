# VPN Sales Telegram Bot (Remnawave)

This bot sells VPN subscriptions with manual SBP payment confirmation and provisions users via Remnawave panel.

## Features
- User flow: choose server location → choose subscription term → pay via SBP (phone) → upload screenshot → admin approves → bot provisions and sends connection key
- Admin tools: list pending orders, approve/reject
- Profile: view active subscriptions and connection keys
- SQLite storage

## Requirements
- Python 3.10+
- Telegram Bot token from @BotFather
- Remnawave API token and base URL

## Setup
1. Create and fill `.env` (copy from `.env.example`):
```
BOT_TOKEN=...
ADMIN_IDS=123456789
SBP_PHONE=+7XXXXXXXXXX
REMNA_API_BASE=https://remna.st/api
REMNA_API_TOKEN=...
DEFAULT_PLAN_NAME=vpn-basic
DATABASE_PATH=bot.db
# Фиксированные UUID сквадов (опционально)
SQUAD_UUID_GERMANY=00000000-0000-0000-0000-000000000000
SQUAD_UUID_LATVIA=11111111-1111-1111-1111-111111111111
```
2. Install dependencies:
```
pip install -r requirements.txt
```
3. Run the bot:
```
python bot.py
```

## Notes
- Adjust `SERVER_LOCATIONS` and `PRICES` in `bot.py` to match your offerings.
- The Remnawave API client (`remna_api.py`) uses placeholder endpoints; confirm and update paths/fields using the docs: [Remnawave API](https://remna.st/api/)
- Payments via SBP are manual: user uploads a receipt screenshot, admin confirms in `/pending`.
