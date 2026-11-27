"""Parser for HUMO card notification messages.

The official HUMO bot sends notifications that look roughly like this::

    🎉 Пополнение
    ➕ 150 000.00 UZS
    📍 HUMO P2P>TASHKENT
    💳 HUMOCARD *1234
    🕓 14:05 27.11.26
    💰 1 250 000.00 UZS

The exact wording differs between languages (Russian, Uzbek, English) and
between app versions, so the parser relies on a combination of emoji markers,
keywords and generic patterns rather than one rigid template.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Iterable, Optional, Tuple

from .models import ParsedNotification, TransactionType

_CURRENCY = r"(?P<cur>UZS|USD|EUR|RUB|сум|so['ʻ‘’`]?m|sum)"
_NUMBER = r"(?P<num>\d{1,3}(?:[   ,.]\d{3})*(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)"

AMOUNT_RE = re.compile(
    r"(?P<sign>[+\-−➕➖])?\s*" + _NUMBER + r"\s*" + _CURRENCY,
    re.IGNORECASE,
)
CARD_RE = re.compile(
    r"(?:\d{4,6}[*xX•·]+|[*xX•·]{1,}\s?)(?P<last4>\d{4})\b"
)
DATETIME_RE = re.compile(
    r"(?P<time>\d{1,2}:\d{2}(?::\d{2})?)\s+(?P<date>\d{2}[./]\d{2}[./]\d{2,4})"
    r"|(?P<date2>\d{2}[./]\d{2}[./]\d{2,4})\s+(?P<time2>\d{1,2}:\d{2}(?::\d{2})?)"
)

CREDIT_MARKERS: Tuple[str, ...] = (
    "➕",
    "пополнение",
    "поступление",
    "зачисление",
    "перевод на карту",
    "получен",
    "to'ldirish",
    "toʻldirish",
    "to‘ldirish",
    "to`ldirish",
    "kirim",
    "tushum",
    "o'tkazma qabul",
    "top-up",
    "top up",
    "incoming",
    "received",
    "credit",
)
DEBIT_MARKERS: Tuple[str, ...] = (
    "➖",
    "списание",
    "оплата",
    "покупка",
    "снятие",
    "перевод с карты",
    "to'lov",
    "toʻlov",
    "to‘lov",
    "chiqim",
    "yechib",
    "xarid",
    "payment",
    "purchase",
    "withdrawal",
    "debit",
)
BALANCE_MARKERS: Tuple[str, ...] = ("💰", "баланс", "остаток", "balans", "qoldiq", "balance")
DESCRIPTION_MARKERS: Tuple[str, ...] = ("📍", "🏪", "🏬")


def parse_amount(value: str) -> Optional[Decimal]:
    """Convert a human-formatted amount (``"1 250 000,50"``) to :class:`Decimal`."""
    s = re.sub(r"[   ]", "", value.strip())
    if not s:
        return None
    if "," in s and "." in s:
        # The right-most separator is the decimal one.
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = f"{head.replace(',', '')}.{tail}" if len(tail) <= 2 else s.replace(",", "")
    elif s.count(".") > 1 or (s.count(".") == 1 and len(s.rpartition(".")[2]) == 3):
        s = s.replace(".", "")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _normalise_currency(value: str) -> str:
    v = value.lower()
    if v in {"сум", "sum"} or v.startswith("so"):
        return "UZS"
    return value.upper()


def _contains(text: str, markers: Iterable[str]) -> bool:
    return any(m in text for m in markers)


def _parse_datetime(text: str) -> Optional[datetime]:
    m = DATETIME_RE.search(text)
    if not m:
        return None
    time_part = m.group("time") or m.group("time2")
    date_part = (m.group("date") or m.group("date2")).replace("/", ".")
    time_fmt = "%H:%M:%S" if time_part.count(":") == 2 else "%H:%M"
    date_fmt = "%d.%m.%Y" if len(date_part.split(".")[-1]) == 4 else "%d.%m.%y"
    try:
        return datetime.strptime(f"{date_part} {time_part}", f"{date_fmt} {time_fmt}")
    except ValueError:
        return None


def parse_message(text: Optional[str]) -> Optional[ParsedNotification]:
    """Parse a HUMO bot notification.

    Returns ``None`` if the text does not look like a transaction notification
    (for example a menu reply or an advertisement).
    """
    if not text or not text.strip():
        return None

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    lowered = text.lower()

    amount: Optional[Decimal] = None
    currency: Optional[str] = None
    sign: Optional[str] = None
    balance: Optional[Decimal] = None
    description: Optional[str] = None
    card_last4: Optional[str] = None

    for line in lines:
        low = line.lower()
        is_balance_line = _contains(low, BALANCE_MARKERS)

        if card_last4 is None:
            card_match = CARD_RE.search(line)
            if card_match:
                card_last4 = card_match.group("last4")

        if description is None and _contains(line, DESCRIPTION_MARKERS):
            description = re.sub(r"^[^\w]+", "", line).strip() or None

        # Card lines contain digits that could be mistaken for amounts.
        search_in = CARD_RE.sub(" ", line)
        amount_match = AMOUNT_RE.search(search_in)
        if not amount_match:
            continue
        value = parse_amount(amount_match.group("num"))
        if value is None:
            continue
        if is_balance_line:
            if balance is None:
                balance = value
        elif amount is None:
            amount = value
            currency = _normalise_currency(amount_match.group("cur"))
            sign = amount_match.group("sign")

    if amount is None or currency is None:
        return None

    if sign in {"+", "➕"}:
        tx_type = TransactionType.CREDIT
    elif sign in {"-", "−", "➖"}:
        tx_type = TransactionType.DEBIT
    elif _contains(lowered, CREDIT_MARKERS) and not _contains(lowered, DEBIT_MARKERS):
        tx_type = TransactionType.CREDIT
    elif _contains(lowered, DEBIT_MARKERS):
        tx_type = TransactionType.DEBIT
    else:
        tx_type = TransactionType.UNKNOWN

    return ParsedNotification(
        type=tx_type,
        amount=amount,
        currency=currency,
        card_last4=card_last4,
        description=description,
        balance=balance,
        performed_at=_parse_datetime(text),
    )


__all__ = ["parse_message", "parse_amount"]
