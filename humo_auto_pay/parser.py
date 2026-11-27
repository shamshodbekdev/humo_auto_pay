"""Parser for HUMO card notification messages.

Real notifications from @HUMOcardbot (Uzbek interface) look like this::

    🎉 To'ldirish                       ← incoming transfer
    ➕ 250.000,00 UZS                   ← amount: "." thousands, "," decimals
    📍 UB Visa to Humo P2P>             ← counterparty, cut to 20 chars
    💳 HUMOCARD *1111                   ← card brand + last 4 digits
    🕓 15:55 27.11.2026                 ← local (Tashkent) time
    💰 412.350,00 UZS                   ← balance after the operation

    💸 To'lov                           ← outgoing payment
    ➖ 120.000,00 UZS
    ⚠️ Komissiya: 0,00 UZS              ← optional fee line
    📍 AO PAYNET S KART NA
    💳 VISA *3333
    ...

    ❌ Karta amaliyotlarini bekor qilish ← a cancelled payment returned to
    ➕ 41.250,00 UZS                       the card: has "➕" but is NOT an
    📍 oplata                              incoming transfer
    ...

The same fields may also arrive flattened onto one line, separated by ``|``::

    To'ldirish | + 58,200.00 UZS | 15:55 27.11.2026 | Karta: ****7349

Russian and English interfaces use the same layout with translated headers,
so the parser relies on emoji markers, keywords and generic patterns rather
than one rigid template.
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
CARD_BRAND_RE = re.compile(
    r"(?P<brand>HUMOCARD|HUMO|UZCARD|VISA|MASTERCARD|MIR|UNIONPAY)\s*(?:\d{4,6})?[*xX•·]",
    re.IGNORECASE,
)
DATETIME_RE = re.compile(
    r"(?P<time>\d{1,2}:\d{2}(?::\d{2})?)\s+(?P<date>\d{2}[./]\d{2}[./]\d{2,4})"
    r"|(?P<date2>\d{2}[./]\d{2}[./]\d{2,4})\s+(?P<time2>\d{1,2}:\d{2}(?::\d{2})?)"
)

# Checked first: a reversal carries "➕" but must never count as a payment.
REVERSAL_MARKERS: Tuple[str, ...] = (
    "❌",
    "bekor qilish",
    "bekor qilindi",
    "отмена",
    "отменена",
    "возврат",
    "cancel",
    "reversal",
    "refund",
)
CREDIT_MARKERS: Tuple[str, ...] = (
    "🎉",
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
    "💸",
    "🏧",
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
    "yechish",
    "xarid",
    "payment",
    "purchase",
    "withdrawal",
    "debit",
)
BALANCE_MARKERS: Tuple[str, ...] = ("💰", "баланс", "остаток", "balans", "qoldiq", "balance")
FEE_MARKERS: Tuple[str, ...] = ("komissiya", "комиссия", "commission", "fee")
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

    # Notifications are usually one field per line, but some clients and forwarders
    # flatten them to a single line with " | " between fields. Treat both separators
    # alike so each field is classified on its own (a balance field must not turn the
    # whole message into a "balance line").
    lines = [seg.strip() for seg in re.split(r"[\r\n|]+", text) if seg.strip()]
    lowered = text.lower()

    amount: Optional[Decimal] = None
    currency: Optional[str] = None
    sign: Optional[str] = None
    balance: Optional[Decimal] = None
    fee: Optional[Decimal] = None
    description: Optional[str] = None
    card_last4: Optional[str] = None
    card_brand: Optional[str] = None

    for line in lines:
        low = line.lower()
        is_balance_line = _contains(low, BALANCE_MARKERS)
        is_fee_line = _contains(low, FEE_MARKERS)

        if card_last4 is None:
            card_match = CARD_RE.search(line)
            if card_match:
                card_last4 = card_match.group("last4")
                brand_match = CARD_BRAND_RE.search(line)
                if brand_match:
                    card_brand = brand_match.group("brand").upper()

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
        elif is_fee_line:
            if fee is None:
                fee = value
        elif amount is None:
            amount = value
            currency = _normalise_currency(amount_match.group("cur"))
            sign = amount_match.group("sign")

    if amount is None or currency is None:
        return None

    header = lines[0].lower()
    if _contains(header, REVERSAL_MARKERS):
        tx_type = TransactionType.REVERSAL
    elif sign in {"+", "➕"}:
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
        card_brand=card_brand,
        description=description,
        balance=balance,
        fee=fee,
        performed_at=_parse_datetime(text),
    )


__all__ = ["parse_message", "parse_amount"]
