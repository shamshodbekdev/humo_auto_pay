from datetime import datetime
from decimal import Decimal

import pytest

from humo_auto_pay import TransactionType, parse_amount, parse_message

RU_CREDIT = """🎉 Пополнение
➕ 150 000.00 UZS
📍 HUMO P2P>TASHKENT
💳 HUMOCARD *1234
🕓 14:05 27.11.26
💰 1 250 000.00 UZS"""

UZ_CREDIT = """✅ Kartaga to'ldirish
+ 75 500,50 so'm
📍 UZCARD-HUMO P2P
💳 9860****5678
🕓 09:30 01.12.2026
💰 Balans: 500 000,00 so'm"""

RU_DEBIT = """💸 Оплата
➖ 32 000.00 UZS
📍 KORZINKA SAMARKAND DARVOZA
💳 HUMOCARD *1234
🕓 18:41 27.11.26
💰 1 218 000.00 UZS"""


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("150 000.00", Decimal("150000.00")),
        ("1 250 000,50", Decimal("1250000.50")),
        ("1,250,000.50", Decimal("1250000.50")),
        ("1.250.000,50", Decimal("1250000.50")),
        ("50000", Decimal("50000")),
        ("12.500", Decimal("12500")),
        ("12.5", Decimal("12.5")),
        ("1 000", Decimal("1000")),
    ],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == expected


def test_parse_russian_credit():
    n = parse_message(RU_CREDIT)
    assert n is not None
    assert n.type is TransactionType.CREDIT
    assert n.amount == Decimal("150000.00")
    assert n.currency == "UZS"
    assert n.card_last4 == "1234"
    assert n.balance == Decimal("1250000.00")
    assert n.description == "HUMO P2P>TASHKENT"
    assert n.performed_at == datetime(2026, 11, 27, 14, 5)


def test_parse_uzbek_credit():
    n = parse_message(UZ_CREDIT)
    assert n is not None
    assert n.type is TransactionType.CREDIT
    assert n.amount == Decimal("75500.50")
    assert n.currency == "UZS"
    assert n.card_last4 == "5678"
    assert n.balance == Decimal("500000.00")
    assert n.performed_at == datetime(2026, 12, 1, 9, 30)


def test_parse_debit():
    n = parse_message(RU_DEBIT)
    assert n is not None
    assert n.type is TransactionType.DEBIT
    assert n.amount == Decimal("32000.00")
    assert n.card_last4 == "1234"


@pytest.mark.parametrize(
    "text",
    [None, "", "   ", "Добро пожаловать в HUMO!", "Выберите карту", "💳 HUMOCARD *1234"],
)
def test_non_transaction_messages(text):
    assert parse_message(text) is None


def test_card_digits_not_taken_as_amount():
    n = parse_message("Пополнение\n💳 HUMOCARD *4321\n➕ 10 000 UZS")
    assert n is not None
    assert n.card_last4 == "4321"
    assert n.amount == Decimal("10000")
