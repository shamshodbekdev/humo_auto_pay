import asyncio
from decimal import Decimal

import pytest

from telethon.sessions import StringSession

from humo_auto_pay import (
    Card,
    CardNotFoundError,
    ClientNotStartedError,
    HumoAutoPay,
    InvalidCardError,
)

# Same layout as real @HUMOcardbot notifications.
CREDIT = (
    "🎉 To'ldirish\n➕ {amount} UZS\n📍 HAMKOR P2P HUMO2HUMO\n"
    "💳 HUMOCARD *{last4}\n🕓 14:05 27.11.2026\n💰 88.400,00 UZS"
)
DEBIT = (
    "💸 To'lov\n➖ {amount} UZS\n📍 BEEPUL P2P>UZ\n"
    "💳 HUMOCARD *{last4}\n🕓 14:12 27.11.2026\n💰 50.931,94 UZS"
)
REVERSAL = (
    "❌ Karta amaliyotlarini bekor qilish\n➕ {amount} UZS\n📍 oplata\n"
    "💳 HUMOCARD *{last4}\n🕓 00:56 27.11.2026\n💰 131.405,20 UZS"
)


def make_client(cards=("9860 0000 0000 1234",)):
    # An in-memory session: nothing connects to Telegram in these tests.
    return HumoAutoPay(1, "hash", session_name=StringSession(), cards=list(cards))


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_card_coercion():
    assert Card.coerce("9860 1111 2222 3333").last4 == "3333"
    assert Card.coerce({"number": "4444", "label": "Shop"}).label == "Shop"
    assert Card.coerce(Card("5555")).masked == "**** 5555"
    with pytest.raises(InvalidCardError):
        Card.coerce("12")
    with pytest.raises(InvalidCardError):
        Card.coerce({"label": "no number"})


def test_get_card():
    humo = make_client()
    assert humo.get_card("1234").number == "9860000000001234"
    with pytest.raises(CardNotFoundError):
        humo.get_card("9999")


def test_callback_receives_matching_payment():
    humo = make_client()
    received = []

    async def scenario():
        humo._callback = received.append
        tx = await humo.process_text(CREDIT.format(amount="50.000,00", last4="1234"), message_id=1)
        assert tx is not None
        # Debits, reversals, foreign cards and duplicate messages are ignored.
        await humo.process_text(DEBIT.format(amount="50.000,00", last4="1234"), message_id=2)
        await humo.process_text(REVERSAL.format(amount="50.000,00", last4="1234"), message_id=4)
        await humo.process_text(CREDIT.format(amount="50.000,00", last4="9999"), message_id=3)
        await humo.process_text(CREDIT.format(amount="50.000,00", last4="1234"), message_id=1)

    run(scenario())
    assert len(received) == 1
    assert received[0].amount == Decimal("50000.00")
    assert received[0].card.last4 == "1234"
    assert received[0].message_id == 1


def test_callback_errors_are_swallowed():
    humo = make_client()

    async def boom(_tx):
        raise RuntimeError("user bug")

    async def scenario():
        humo._callback = boom
        return await humo.process_text(CREDIT.format(amount="1.000,00", last4="1234"))

    assert run(scenario()) is not None


def test_wait_for_payment_exact_amount():
    humo = make_client()

    async def scenario():
        humo._running = True
        waiter = asyncio.ensure_future(humo.wait_for_payment("50017", card="1234", timeout=1))
        await asyncio.sleep(0)
        # A reversal with the same amount must not satisfy the waiter.
        await humo.process_text(REVERSAL.format(amount="50.017,00", last4="1234"))
        await humo.process_text(CREDIT.format(amount="50.000,00", last4="1234"))
        assert not waiter.done()
        await humo.process_text(CREDIT.format(amount="50.017,00", last4="1234"))
        return await waiter

    tx = run(scenario())
    assert tx.amount == Decimal("50017")


def test_wait_for_payment_timeout_and_validation():
    humo = make_client()

    async def scenario():
        with pytest.raises(ClientNotStartedError):
            await humo.wait_for_payment(100)
        humo._running = True
        with pytest.raises(CardNotFoundError):
            await humo.wait_for_payment(100, card="0000")
        with pytest.raises(asyncio.TimeoutError):
            await humo.wait_for_payment(100, timeout=0.01)
        assert humo._waiters == []

    run(scenario())
