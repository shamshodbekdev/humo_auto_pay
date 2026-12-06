# humo_auto_pay

[![Python](https://img.shields.io/badge/python-3.8%2B-blue.svg)](https://www.python.org/)
[![Telethon](https://img.shields.io/badge/telethon-1.28%2B-2CA5E0.svg)](https://github.com/LonamiWebs/Telethon)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**Automatic HUMO card payment confirmation for Python apps and Telegram bots.**

`humo_auto_pay` signs in to Telegram as your own account, listens to the
notifications that the official HUMO bot ([@HUMOcardbot](https://t.me/HUMOcardbot))
sends whenever money arrives on your card, and turns each incoming transfer into
a typed `Transaction` object. Your code can then confirm orders, top up balances
or unlock content — with no payment provider, no merchant contract and no fees.

```python
from humo_auto_pay import HumoAutoPay

humo = HumoAutoPay(api_id, api_hash, cards=["9860 1234 5678 1234"])

async def on_payment(tx):
    print(f"+{tx.amount} {tx.currency} on {tx.card.masked}")

await humo.start(on_payment)
```

---

## Contents

- [How it works](#how-it-works)
- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Getting `api_id` and `api_hash`](#getting-api_id-and-api_hash)
- [Quick start](#quick-start)
- [Integrating with an Aiogram 3 bot](#integrating-with-an-aiogram-3-bot)
- [API reference](#api-reference)
- [Supported message formats](#supported-message-formats)
- [Logging](#logging)
- [Security notes](#security-notes)
- [Running tests](#running-tests)
- [Project structure](#project-structure)
- [License](#license)

## How it works

```
Customer ──transfer──▶ Your HUMO card
                              │
                              ▼
                 @HUMOcardbot sends a notification
                 to your Telegram account
                              │
                              ▼
        humo_auto_pay (Telethon userbot) parses the message
                              │
               amount + last 4 card digits match?
                              │
                              ▼
          your callback / wait_for_payment() receives a Transaction
```

The recommended pattern for shops and bots is **unique amounts**: instead of
asking every customer for `50 000 UZS`, ask for `50 017 UZS`, `50 342 UZS`, …
When a transfer with exactly that amount reaches the expected card, you know
+which order it belongs to.

## Features

- **Async-first** — built on Telethon and `asyncio`; runs in the same event loop as your bot.
- **Two integration styles** — a global `callback` for every payment, and `await wait_for_payment(amount, card, timeout)` for per-order flows.
- **Robust parser** — understands Russian, Uzbek (Latin) and English notifications, the bot's real number format (`250.000,00`) as well as `150 000.00` and `1,250,000.50` and both `*1234` and `9860****1234` card masks.
- **Only real income**: payments, withdrawals, **cancelled-operation refunds** (which also carry `➕`), unknown cards, duplicate and non-transaction messages are filtered out.
- **Typed models** — `Transaction` and `Card` dataclasses with `Decimal` amounts (no floating point errors with money).
- **Safe callbacks** — exceptions inside your callback are logged and never stop the listener.
- **Clear errors** — `SessionError`, `CardNotFoundError`, `InvalidCardError`, `ClientNotStartedError`.
- **Standard logging** — everything goes through the `humo_auto_pay` logger.

## Requirements

- Python **3.8+**
- A Telegram account that has **@HUMOcardbot** connected to your HUMO card(s) with notifications enabled
- Telegram `api_id` and `api_hash` (see below)

## Installation

From GitHub:

```bash
pip install git+https://github.com/shamshodbekdev/humo_auto_pay.git
```

With `.env` support used by the examples:

```bash
pip install "humo_auto_pay[dotenv] @ git+https://github.com/shamshodbekdev/humo_auto_pay.git"
```

For local development:

```bash
git clone https://github.com/shamshodbekdev/humo_auto_pay.git
cd humo_auto_pay
python -m venv venv && source venv/bin/activate
pip install -e ".[dev]"
```

## Getting `api_id` and `api_hash`

Telegram requires every client application — including userbots — to have its
own API credentials.

1. Open **[my.telegram.org](https://my.telegram.org)** and log in with the phone
   number of the account that receives HUMO notifications. Telegram sends the
   login code to your Telegram app (not by SMS).
2. Click **API development tools**.
3. Fill in the form — only *App title* and *Short name* are required
   (for example `HumoAutoPay` / `humoautopay`). *Platform* can be **Desktop**,
   *URL* may be left empty.
4. Click **Create application**.
5. Copy **App api_id** (a number) and **App api_hash** (a 32-character string).

Put them in a `.env` file (see [`.env.example`](.env.example)):

```dotenv
API_ID=1234567
API_HASH=0123456789abcdef0123456789abcdef
SESSION_NAME=humo_auto_pay
HUMO_CARDS=9860123456781234
```

> **Keep `api_hash` and the `.session` file secret.** Anyone who has them can
> act as your Telegram account. Both are already excluded in `.gitignore`.

## Quick start

```python
import asyncio
import logging
import os

from dotenv import load_dotenv
from humo_auto_pay import HumoAutoPay, SessionError, Transaction

load_dotenv()
logging.basicConfig(level=logging.INFO)


async def on_payment(tx: Transaction) -> None:
    print(f"Received {tx.amount:,} {tx.currency} on {tx.card}")


async def main() -> None:
    humo = HumoAutoPay(
        api_id=int(os.environ["API_ID"]),
        api_hash=os.environ["API_HASH"],
        session_name="humo_auto_pay",
        cards=[
            "9860 1234 5678 1234",                            # plain string
            {"number": "9860876543215678", "label": "Shop"},  # dict with a label
        ],
    )
    try:
        await humo.start(on_payment)       # runs until disconnected
    except SessionError:
        await humo.login()                 # first run: asks phone + code in the terminal
        await humo.start(on_payment)


asyncio.run(main())
```

On the first run Telethon asks for your phone number, the login code and (if
enabled) your two-step verification password, then stores the session in
`humo_auto_pay.session`. Subsequent runs start silently.

A ready-to-run version lives in [`examples/basic_usage.py`](examples/basic_usage.py).

## Integrating with an Aiogram 3 bot

Both Aiogram and Telethon are `asyncio` libraries, so they share one event loop.
Start the listener with `block=False`, then start polling as usual.

```python
import asyncio
import os
import random
from decimal import Decimal

from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import Message

from humo_auto_pay import HumoAutoPay, Transaction

PRICE = Decimal("50000")
CARD = "9860123456781234"

bot = Bot(os.environ["BOT_TOKEN"])
dp = Dispatcher()
humo = HumoAutoPay(
    api_id=int(os.environ["API_ID"]),
    api_hash=os.environ["API_HASH"],
    session_name="humo_auto_pay",
    cards=[CARD],
)


@dp.message(Command("buy"))
async def buy(message: Message) -> None:
    # A unique amount identifies this order: 50 001 … 50 999 UZS
    amount = PRICE + random.randint(1, 999)
    await message.answer(
        f"Transfer exactly <b>{amount:,} UZS</b> to <code>{CARD}</code>.\n"
        "Your payment will be confirmed automatically.",
        parse_mode="HTML",
    )
    try:
        tx = await humo.wait_for_payment(amount, card=CARD, timeout=15 * 60)
    except asyncio.TimeoutError:
        await message.answer("⏰ Payment time expired. Send /buy to try again.")
        return

    await message.answer(f"✅ Payment of {tx.amount:,} {tx.currency} received. Thank you!")
    # grant access, save to DB, etc.


async def notify_admin(tx: Transaction) -> None:
    """Optional: called for *every* incoming payment."""
    await bot.send_message(int(os.environ["ADMIN_ID"]), f"💰 +{tx.amount:,} UZS on {tx.card}")


async def main() -> None:
    await humo.start(notify_admin, block=False)   # non-blocking
    try:
        await dp.start_polling(bot)
    finally:
        await humo.stop()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
```

> Create the session file once with [`examples/basic_usage.py`](examples/basic_usage.py)
> (or `await humo.login()`) before running the bot on a server — a headless
> process cannot answer the login prompt.

A complete example that also prevents amount collisions between concurrent
orders is in [`examples/aiogram_bot.py`](examples/aiogram_bot.py).

## API reference

### `HumoAutoPay`

```python
HumoAutoPay(
    api_id: int,
    api_hash: str,
    session_name: str | telethon.sessions.Session = "humo_auto_pay",
    cards: Iterable[str | dict | Card] | None = None,
    bot_username: str = "@HUMOcardbot",
    *,
    process_edits: bool = False,
    **telethon_kwargs,
)
```

| Parameter | Description |
|---|---|
| `api_id`, `api_hash` | Credentials from my.telegram.org. |
| `session_name` | Session file name, or any Telethon `Session` (e.g. `StringSession(os.environ["SESSION"])` for containers). |
| `cards` | Cards to watch. Full numbers or just the last 4 digits; dicts accept `number` and optional `label`. If empty, payments to **any** card are reported. |
| `bot_username` | Notification bot. Defaults to `@HUMOcardbot`. |
| `process_edits` | Also handle edited bot messages. |
| `**telethon_kwargs` | Forwarded to `telethon.TelegramClient` (proxy, device model, …). |

| Method | Description |
|---|---|
| `await start(callback=None, *, block=True)` | Connects, verifies the session and starts listening. `callback` may be sync or async. With `block=False` it returns immediately. Raises `SessionError` if the session is not authorized. |
| `await wait_for_payment(amount, card=None, timeout=None)` | Waits for a payment of **exactly** `amount` (optionally on a specific card). Returns a `Transaction`, raises `asyncio.TimeoutError`. Each payment resolves at most one waiter. |
| `await stop()` | Disconnects and cancels pending waiters. |
| `await login(phone=None)` | Interactive login that creates the session file. |
| `add_card(card)` / `remove_card(card)` / `get_card(last4)` | Manage watched cards at runtime. `get_card` / `remove_card` raise `CardNotFoundError`. |
| `await process_text(text, message_id=None)` | Feed a notification text manually (useful for tests or other sources). |
| `cards`, `client`, `is_running` | Registered cards, the underlying `TelegramClient`, running state. |

`HumoAutoPay` is also an async context manager:

```python
async with HumoAutoPay(api_id, api_hash, cards=[CARD]) as humo:
    tx = await humo.wait_for_payment(50_017, timeout=600)
```

### `Transaction`

| Field | Type | Example |
|---|---|---|
| `amount` | `Decimal` | `Decimal("150000.00")` |
| `currency` | `str` | `"UZS"` |
| `card` | `Card` | `Card(number="9860…1234", label="Shop")` |
| `card_last4` | `str` (property) | `"1234"` |
| `type` | `TransactionType` | `TransactionType.CREDIT` |
| `description` | `str \| None` | `"HUMO P2P>TASHKENT"` |
| `balance` | `Decimal \| None` | Card balance after the operation |
| `fee` | `Decimal \| None` | Commission, if the bot reported one |
| `performed_at` | `datetime \| None` | Time printed in the notification |
| `received_at` | `datetime` | When the library processed it |
| `message_id` | `int \| None` | Telegram message ID |
| `raw_text` | `str` | Original notification text |

`tx.to_dict()` returns a JSON-serialisable dictionary.

### Exceptions

All inherit from `HumoAutoPayError`.

| Exception | Raised when |
|---|---|
| `SessionError` | Session file is missing, unauthorized, revoked, or the bot cannot be resolved. |
| `CardNotFoundError` | A card that is not registered is referenced (`.last4` holds the digits). |
| `InvalidCardError` | A card definition has fewer than 4 digits or an unknown shape. |
| `ClientNotStartedError` | `wait_for_payment()` was called before `start()`. |

### Parser

The parser is usable on its own:

```python
from humo_auto_pay import parse_message

n = parse_message(text)
if n and n.type.value == "credit":
    print(n.amount, n.card_last4, n.balance)
```

## Supported message formats

The parser is built and tested against real @HUMOcardbot notifications.
The bot uses one fixed layout, with `.` for thousands and `,` for decimals:

```text
🎉 To'ldirish                 💸 To'lov                    ❌ Karta amaliyotlarini bekor qilish
➕ 250.000,00 UZS             ➖ 120.000,00 UZS            ➕ 41.250,00 UZS
📍 UB Visa to Humo P2P>       ⚠️ Komissiya: 0,00 UZS       📍 oplata
💳 HUMOCARD *1111             📍 AO PAYNET S KART NA       💳 HUMOCARD *4444
🕓 15:55 27.11.2026           💳 VISA *3333                🕓 00:56 27.11.2026
💰 412.350,00 UZS             🕓 22:37 26.11.2026          💰 131.405,20 UZS
                              💰 98.215,40 UZS
```

| Notification | Parsed as | Reported as a payment? |
|---|---|---|
| `🎉 To'ldirish` / `Пополнение` with `➕` | `TransactionType.CREDIT` | **Yes** (if the card is registered) |
| `💸 To'lov` / `🏧` cash withdrawal with `➖` | `TransactionType.DEBIT` | No |
| `❌ Karta amaliyotlarini bekor qilish` (cancelled operation) with `➕` | `TransactionType.REVERSAL` | **No.** It is a refund of an earlier purchase, even though it has a `➕` sign |
| Menus, greetings, ads | `None` | No |

What gets extracted from each line:

- `💰` line → `balance`, never the amount.
- `⚠️ Komissiya` line → `fee`, never the amount.
- `💳 HUMOCARD *1111` → `card_last4 = "1111"` and `card_brand = "HUMOCARD"` (`VISA`, `UZCARD`, … also work).
- `📍` line → `description` (the bot cuts it to 20 characters).
- `🕓` line → `performed_at`, as a naive `datetime` in the bot's local time (Tashkent, UTC+5).

Russian and English headers, space or comma thousands separators
(`150 000.00`, `1,250,000.50`), a plain `+` sign and full masks such as
`9860****5678` are handled too. If you find a format that isn't recognised,
please open an issue with an anonymised sample.

## Logging

The library logs to the `humo_auto_pay` logger and is silent by default.

```python
import logging

logging.basicConfig(level=logging.INFO)
logging.getLogger("humo_auto_pay").setLevel(logging.DEBUG)  # see every parsed message
```

## Security notes

- The library uses a **user account**, not a bot token. Treat the `.session`
  file like a password; never commit it (it is in `.gitignore`).
- For Docker/servers, prefer `StringSession` stored in a secret manager.
- Only messages from the configured `bot_username` are processed, so other
  chats cannot fake a payment.
- Always use unique amounts or other order identifiers — two customers
  sending the same amount at the same time cannot otherwise be told apart.

## Running tests

```bash
pip install -e ".[dev]"
pytest
```

The tests do not connect to Telegram.

## Project structure

```
humo_auto_pay/
├── humo_auto_pay/
│   ├── __init__.py      # public API
│   ├── client.py        # HumoAutoPay – Telethon listener
│   ├── parser.py        # notification parser
│   ├── models.py        # Card, Transaction, TransactionType
│   └── exceptions.py    # custom errors
├── examples/
│   ├── basic_usage.py
│   └── aiogram_bot.py
├── tests/
├── pyproject.toml
├── requirements.txt
└── LICENSE
```

## Disclaimer

This is an independent open-source project and is not affiliated with,
endorsed by, or supported by HUMO or Telegram. Automating a user account is
subject to [Telegram's Terms of Service](https://core.telegram.org/api/terms);
use it responsibly.

## License

[MIT](LICENSE) © Shamshodbek

---

## Contributing
Contributions, issues, and feature requests are welcome! 
Feel free to check the [issues page](https://github.com/shamshodbekdev/humo_auto_pay/issues).

## License
This project is [MIT](https://choosealicense.com/licenses/mit/) licensed.
