"""Basic usage: print every incoming HUMO payment.

    pip install "humo_auto_pay[dotenv] @ git+https://github.com/shamshodbekdev/humo_auto_pay.git"
    cp .env.example .env   # fill in your values
    python examples/basic_usage.py

The first run asks for your phone number and login code to create the
Telethon session file. Later runs reuse it silently.
"""

import asyncio
import logging
import os

from dotenv import load_dotenv

from humo_auto_pay import HumoAutoPay, SessionError, Transaction

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


async def on_payment(tx: Transaction) -> None:
    print(f"Received {tx.amount:,} {tx.currency} on {tx.card} — {tx.description or 'no description'}")


async def main() -> None:
    humo = HumoAutoPay(
        api_id=int(os.environ["API_ID"]),
        api_hash=os.environ["API_HASH"],
        session_name=os.getenv("SESSION_NAME", "humo_auto_pay"),
        cards=[c.strip() for c in os.environ["HUMO_CARDS"].split(",") if c.strip()],
    )

    try:
        await humo.start(on_payment)  # blocks until disconnected
    except SessionError:
        # No session yet: log in interactively once, then start again.
        await humo.login()
        await humo.start(on_payment)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
