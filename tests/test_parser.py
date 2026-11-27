"""Parser tests.

The ``REAL_*`` samples reproduce real @HUMOcardbot notifications byte for byte
in structure (emoji, line order, number format, 20-char counterparty cut-off);
only card digits, amounts and balances were changed for privacy.
"""

from datetime import datetime
from decimal import Decimal

import pytest

from humo_auto_pay import TransactionType, parse_amount, parse_message

# --- real formats (Uzbek interface) -----------------------------------------

REAL_P2P_CREDIT = """🎉 To'ldirish
➕ 250.000,00 UZS
📍 UB Visa to Humo P2P>
💳 HUMOCARD *1111
🕓 15:55 27.11.2026
💰 412.350,00 UZS"""

REAL_CREDIT_WITH_KOPEKS = """🎉 To'ldirish
➕ 45.017,32 UZS
📍 MultiTransfer to Ope
💳 HUMOCARD *2222
🕓 01:46 27.11.2026
💰 223.410,75 UZS"""

REAL_PAYMENT = """💸 To'lov
➖ 287.450,30 UZS
📍 ASTERIUM TOP WALL OP
💳 HUMOCARD *1111
🕓 15:58 27.11.2026
💰 104.267,90 UZS"""

REAL_PAYMENT_WITH_FEE = """💸 To'lov
➖ 120.000,00 UZS
⚠️ Komissiya: 0,00 UZS
📍 AO PAYNET S KART NA
💳 VISA *3333
🕓 22:37 26.11.2026
💰 98.215,40 UZS"""

REAL_REVERSAL = """❌ Karta amaliyotlarini bekor qilish
➕ 41.250,00 UZS
📍 oplata
💳 HUMOCARD *4444
🕓 00:56 27.11.2026
💰 131.405,20 UZS"""

# --- other layouts the parser should tolerate --------------------------------

RU_CREDIT = """🎉 Пополнение
➕ 150 000.00 UZS
📍 HUMO P2P>TASHKENT
💳 HUMOCARD *1234
🕓 14:05 27.11.26
💰 1 250 000.00 UZS"""

UZ_CREDIT_NO_EMOJI_SIGN = """✅ Kartaga to'ldirish
+ 75 500,50 so'm
📍 UZCARD-HUMO P2P
💳 9860****5678
🕓 09:30 01.12.2026
💰 Balans: 500 000,00 so'm"""


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("250.000,00", Decimal("250000.00")),
        ("45.017,32", Decimal("45017.32")),
        ("1.250.000,50", Decimal("1250000.50")),
        ("0,00", Decimal("0.00")),
        ("150 000.00", Decimal("150000.00")),
        ("1 250 000,50", Decimal("1250000.50")),
        ("1,250,000.50", Decimal("1250000.50")),
        ("50000", Decimal("50000")),
        ("12.500", Decimal("12500")),
        ("12.5", Decimal("12.5")),
        ("1 000", Decimal("1000")),
    ],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == expected


def test_real_p2p_credit():
    n = parse_message(REAL_P2P_CREDIT)
    assert n is not None
    assert n.type is TransactionType.CREDIT
    assert n.amount == Decimal("250000.00")
    assert n.currency == "UZS"
    assert n.card_last4 == "1111"
    assert n.card_brand == "HUMOCARD"
    assert n.balance == Decimal("412350.00")  # balance is never taken as the amount
    assert n.description == "UB Visa to Humo P2P>"
    assert n.performed_at == datetime(2026, 11, 27, 15, 55)
    assert n.fee is None


def test_real_credit_with_kopeks():
    n = parse_message(REAL_CREDIT_WITH_KOPEKS)
    assert n is not None
    assert n.type is TransactionType.CREDIT
    assert n.amount == Decimal("45017.32")
    assert n.card_last4 == "2222"
    assert n.balance == Decimal("223410.75")


def test_real_payment_is_debit():
    n = parse_message(REAL_PAYMENT)
    assert n is not None
    assert n.type is TransactionType.DEBIT
    assert n.amount == Decimal("287450.30")
    assert n.balance == Decimal("104267.90")


def test_real_payment_with_fee_line():
    n = parse_message(REAL_PAYMENT_WITH_FEE)
    assert n is not None
    assert n.type is TransactionType.DEBIT
    assert n.amount == Decimal("120000.00")
    assert n.fee == Decimal("0.00")
    assert n.card_last4 == "3333"
    assert n.card_brand == "VISA"
    assert n.description == "AO PAYNET S KART NA"


def test_real_reversal_is_not_a_credit():
    # Has a "➕" amount, but it is a cancelled purchase returned to the card.
    n = parse_message(REAL_REVERSAL)
    assert n is not None
    assert n.type is TransactionType.REVERSAL
    assert n.amount == Decimal("41250.00")
    assert n.card_last4 == "4444"


def test_russian_credit():
    n = parse_message(RU_CREDIT)
    assert n is not None
    assert n.type is TransactionType.CREDIT
    assert n.amount == Decimal("150000.00")
    assert n.balance == Decimal("1250000.00")
    assert n.performed_at == datetime(2026, 11, 27, 14, 5)


def test_uzbek_credit_with_plain_plus_and_full_mask():
    n = parse_message(UZ_CREDIT_NO_EMOJI_SIGN)
    assert n is not None
    assert n.type is TransactionType.CREDIT
    assert n.amount == Decimal("75500.50")
    assert n.card_last4 == "5678"
    assert n.balance == Decimal("500000.00")


@pytest.mark.parametrize(
    "text",
    [None, "", "   ", "Assalomu alaykum! HUMO botiga xush kelibsiz", "💳 HUMOCARD *1234"],
)
def test_non_transaction_messages(text):
    assert parse_message(text) is None


def test_card_digits_not_taken_as_amount():
    n = parse_message("🎉 To'ldirish\n💳 HUMOCARD *4321\n➕ 10.000,00 UZS")
    assert n is not None
    assert n.card_last4 == "4321"
    assert n.amount == Decimal("10000.00")


# --- single-line format ("field | field | ...") ------------------------------

SINGLE_LINE_CREDIT = "To'ldirish | + 58,200.00 UZS | 15:55 27.11.2026 | Karta: ****7349"

SINGLE_LINE_FULL = (
    "🎉 To'ldirish | ➕ 250.000,00 UZS | 📍 UB Visa to Humo P2P> | "
    "💳 HUMOCARD *1111 | 🕓 15:55 27.11.2026 | 💰 412.350,00 UZS"
)


def test_single_line_credit():
    n = parse_message(SINGLE_LINE_CREDIT)
    assert n is not None
    assert n.type is TransactionType.CREDIT
    assert n.amount == Decimal("58200.00")
    assert n.currency == "UZS"
    assert n.card_last4 == "7349"
    assert n.performed_at == datetime(2026, 11, 27, 15, 55)


def test_single_line_with_balance_keeps_amount_and_balance_apart():
    n = parse_message(SINGLE_LINE_FULL)
    assert n is not None
    assert n.type is TransactionType.CREDIT
    assert n.amount == Decimal("250000.00")
    assert n.balance == Decimal("412350.00")
    assert n.card_last4 == "1111"
    assert n.card_brand == "HUMOCARD"
    assert n.description == "UB Visa to Humo P2P>"


def test_single_line_matches_multi_line_equivalent():
    multi = SINGLE_LINE_FULL.replace(" | ", "\n")
    assert parse_message(SINGLE_LINE_FULL) == parse_message(multi)


def test_single_line_payment_with_fee_is_debit():
    n = parse_message("💸 To'lov | ➖ 120.000,00 UZS | ⚠️ Komissiya: 1.200,00 UZS | 💳 VISA *3333")
    assert n is not None
    assert n.type is TransactionType.DEBIT
    assert n.amount == Decimal("120000.00")
    assert n.fee == Decimal("1200.00")


def test_single_line_reversal_is_not_a_credit():
    n = parse_message("❌ Karta amaliyotlarini bekor qilish | ➕ 41.250,00 UZS | 💳 HUMOCARD *1111")
    assert n is not None
    assert n.type is TransactionType.REVERSAL
