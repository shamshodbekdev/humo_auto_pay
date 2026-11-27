"""Aiogram 3 bot that sells access after an exact-amount HUMO transfer.

Flow:
1. User sends /buy.
2. Bot replies with a unique amount (base price + small random tail) and the card.
3. As soon as the transfer arrives, the bot confirms the payment.

    pip install aiogram "humo_auto_pay[dotenv] @ git+https://github.com/shamshodbekdev/humo_auto_pay.git"
    python examples/aiogram_bot.py
"""

import asyncio
import logging
import os
import random
from decimal import Decimal
from typing import Set

from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import Message
from dotenv import load_dotenv

from humo_auto_pay import HumoAutoPay

load_dotenv()
logging.basicConfig(level=logging.INFO)

PRICE = Decimal("50000")
CARD_NUMBER = os.environ["HUMO_CARDS"].split(",")[0].strip()
PAYMENT_TIMEOUT = 15 * 60  # seconds

bot = Bot(os.environ["BOT_TOKEN"])
dp = Dispatcher()
humo = HumoAutoPay(
    api_id=int(os.environ["API_ID"]),
    api_hash=os.environ["API_HASH"],
    session_name=os.getenv("SESSION_NAME", "humo_auto_pay"),
    cards=[CARD_NUMBER],
)
pending_amounts: Set[Decimal] = set()


def unique_amount() -> Decimal:
    """Price plus a 1-999 UZS tail so concurrent orders never collide."""
    while True:
        amount = PRICE + random.randint(1, 999)
        if amount not in pending_amounts:
            pending_amounts.add(amount)
            return amount


@dp.message(Command("buy"))
async def buy(message: Message) -> None:
    amount = unique_amount()
    await message.answer(
        f"Please transfer exactly <b>{amount:,} UZS</b> to card <code>{CARD_NUMBER}</code>.\n"
        f"The payment is confirmed automatically within seconds.",
        parse_mode="HTML",
    )
    try:
        tx = await humo.wait_for_payment(amount, card=CARD_NUMBER, timeout=PAYMENT_TIMEOUT)
    except asyncio.TimeoutError:
        await message.answer("Payment time expired. Send /buy to try again.")
    else:
        await message.answer(f"Payment of {tx.amount:,} {tx.currency} received. Thank you!")
    finally:
        pending_amounts.discard(amount)


async def main() -> None:
    await humo.start(block=False)  # listen in the background on the same event loop
    try:
        await dp.start_polling(bot)
    finally:
        await humo.stop()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
