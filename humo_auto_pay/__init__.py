"""humo_auto_pay - automatic HUMO card payment detection via Telegram.

Example::

    from humo_auto_pay import HumoAutoPay

    humo = HumoAutoPay(api_id, api_hash, cards=["9860 1234 5678 1234"])

    async def on_payment(tx):
        print(tx.amount, tx.card.masked)

    await humo.start(on_payment)
"""

import logging

from .client import DEFAULT_BOT_USERNAME, HumoAutoPay
from .exceptions import (
    CardNotFoundError,
    ClientNotStartedError,
    HumoAutoPayError,
    InvalidCardError,
    SessionError,
)
from .models import Card, ParsedNotification, Transaction, TransactionType
from .parser import parse_amount, parse_message

__version__ = "0.1.0"

logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__ = [
    "HumoAutoPay",
    "DEFAULT_BOT_USERNAME",
    "Card",
    "Transaction",
    "TransactionType",
    "ParsedNotification",
    "parse_message",
    "parse_amount",
    "HumoAutoPayError",
    "SessionError",
    "CardNotFoundError",
    "InvalidCardError",
    "ClientNotStartedError",
    "__version__",
]
