"""Data models used by :mod:`humo_auto_pay`."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Mapping, Optional, Union

from .exceptions import InvalidCardError

_DIGITS = re.compile(r"\D")


class TransactionType(str, Enum):
    """Direction of money movement described by a notification."""

    CREDIT = "credit"
    """Money was received (top-up, incoming P2P transfer)."""

    DEBIT = "debit"
    """Money was spent or sent."""

    REVERSAL = "reversal"
    """A cancelled card operation was returned to the card.

    The bot shows these with a ``➕`` sign, but they are refunds of an earlier
    payment, not incoming transfers, so they are never reported as payments.
    """

    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Card:
    """A Humo card that the client should watch.

    Only the last four digits are needed to match notifications, so either a
    full card number or just the last four digits may be supplied.
    """

    number: str
    label: Optional[str] = None

    def __post_init__(self) -> None:
        digits = _DIGITS.sub("", str(self.number))
        if len(digits) < 4:
            raise InvalidCardError(
                f"Card number must contain at least 4 digits, got {self.number!r}"
            )
        object.__setattr__(self, "number", digits)

    @property
    def last4(self) -> str:
        """The last four digits of the card number."""
        return self.number[-4:]

    @property
    def masked(self) -> str:
        """A display-safe representation such as ``**** 1234``."""
        return f"**** {self.last4}"

    @classmethod
    def coerce(cls, value: "CardLike") -> "Card":
        """Build a :class:`Card` from a string, mapping or existing card."""
        if isinstance(value, Card):
            return value
        if isinstance(value, (str, int)):
            return cls(str(value))
        if isinstance(value, Mapping):
            number = value.get("number") or value.get("card") or value.get("last4")
            if number is None:
                raise InvalidCardError(
                    f"Card mapping needs a 'number' key, got {dict(value)!r}"
                )
            return cls(str(number), label=value.get("label") or value.get("name"))
        raise InvalidCardError(f"Unsupported card definition: {value!r}")

    def __str__(self) -> str:
        return f"{self.label} ({self.masked})" if self.label else self.masked


CardLike = Union[Card, str, int, Mapping[str, Any]]


@dataclass(frozen=True)
class ParsedNotification:
    """Raw structured data extracted from a single bot message."""

    type: TransactionType
    amount: Decimal
    currency: str
    card_last4: Optional[str] = None
    card_brand: Optional[str] = None
    description: Optional[str] = None
    balance: Optional[Decimal] = None
    fee: Optional[Decimal] = None
    performed_at: Optional[datetime] = None


@dataclass(frozen=True)
class Transaction:
    """A confirmed incoming payment on one of the registered cards."""

    amount: Decimal
    currency: str
    card: Card
    type: TransactionType = TransactionType.CREDIT
    description: Optional[str] = None
    balance: Optional[Decimal] = None
    fee: Optional[Decimal] = None
    performed_at: Optional[datetime] = None
    message_id: Optional[int] = None
    received_at: datetime = field(default_factory=datetime.now)
    raw_text: str = field(default="", repr=False)

    @property
    def card_last4(self) -> str:
        return self.card.last4

    def to_dict(self) -> dict:
        """Return a JSON-friendly representation of the transaction."""
        return {
            "amount": str(self.amount),
            "currency": self.currency,
            "card_last4": self.card.last4,
            "card_label": self.card.label,
            "type": self.type.value,
            "description": self.description,
            "balance": str(self.balance) if self.balance is not None else None,
            "fee": str(self.fee) if self.fee is not None else None,
            "performed_at": self.performed_at.isoformat() if self.performed_at else None,
            "message_id": self.message_id,
            "received_at": self.received_at.isoformat(),
        }


__all__ = [
    "Card",
    "CardLike",
    "ParsedNotification",
    "Transaction",
    "TransactionType",
]
