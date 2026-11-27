"""Telethon-based listener for HUMO card payment notifications."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections import deque
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Awaitable, Callable, Deque, Dict, Iterable, List, Optional, Set, Union

from telethon import TelegramClient, events
from telethon.errors import (
    AuthKeyDuplicatedError,
    AuthKeyUnregisteredError,
    SessionPasswordNeededError,
    UserDeactivatedBanError,
)
from telethon.sessions import Session

from .exceptions import CardNotFoundError, ClientNotStartedError, SessionError
from .models import Card, CardLike, ParsedNotification, Transaction, TransactionType
from .parser import parse_message

logger = logging.getLogger("humo_auto_pay")

PaymentCallback = Callable[[Transaction], Union[None, Awaitable[None]]]
AmountLike = Union[Decimal, int, float, str]

DEFAULT_BOT_USERNAME = "@HUMOcardbot"


@dataclass
class _Waiter:
    amount: Decimal
    last4: Optional[str]
    future: "asyncio.Future[Transaction]"


class HumoAutoPay:
    """Listen to HUMO card notifications and report incoming payments.

    The client logs in to Telegram as a regular user account (a "userbot")
    that is subscribed to the official HUMO bot, reads every notification the
    bot sends and turns successful incoming transfers on the registered cards
    into :class:`~humo_auto_pay.models.Transaction` objects.

    :param api_id: Telegram API ID from https://my.telegram.org.
    :param api_hash: Telegram API hash from https://my.telegram.org.
    :param session_name: Path/name of the Telethon session file, or a
        Telethon :class:`~telethon.sessions.Session` instance
        (e.g. ``StringSession``).
    :param cards: Cards to watch. Each item can be a card number string,
        a dict such as ``{"number": "9860...1234", "label": "Main"}`` or a
        :class:`~humo_auto_pay.models.Card`. Only the last four digits are
        used for matching. If empty, payments to any card are reported.
    :param bot_username: Username of the notification bot.
    :param process_edits: Also process edited bot messages.
    :param telethon_kwargs: Extra keyword arguments forwarded to
        :class:`telethon.TelegramClient`.
    """

    def __init__(
        self,
        api_id: int,
        api_hash: str,
        session_name: Union[str, Session] = "humo_auto_pay",
        cards: Optional[Iterable[CardLike]] = None,
        bot_username: str = DEFAULT_BOT_USERNAME,
        *,
        process_edits: bool = False,
        **telethon_kwargs: Any,
    ) -> None:
        if not api_id or not api_hash:
            raise ValueError("api_id and api_hash are required")

        self.api_id = int(api_id)
        self.api_hash = api_hash
        self.session_name = session_name
        self.bot_username = bot_username
        self.process_edits = process_edits

        self._cards: Dict[str, Card] = {}
        for item in cards or ():
            self.add_card(item)

        self._client = TelegramClient(session_name, self.api_id, api_hash, **telethon_kwargs)
        self._callback: Optional[PaymentCallback] = None
        self._waiters: List[_Waiter] = []
        self._seen_ids: Deque[int] = deque(maxlen=1000)
        self._seen_set: Set[int] = set()
        self._bot_id: Optional[int] = None
        self._running = False

    # ------------------------------------------------------------------ cards

    @property
    def cards(self) -> List[Card]:
        """The cards currently being watched."""
        return list(self._cards.values())

    def add_card(self, card: CardLike) -> Card:
        """Register a card to watch and return the normalised :class:`Card`."""
        c = Card.coerce(card)
        if c.last4 in self._cards:
            logger.warning("Card ending %s registered twice; replacing", c.last4)
        self._cards[c.last4] = c
        return c

    def remove_card(self, card: CardLike) -> None:
        """Stop watching a card."""
        last4 = Card.coerce(card).last4
        if self._cards.pop(last4, None) is None:
            raise CardNotFoundError(last4)

    def get_card(self, last4: str) -> Card:
        """Return the registered card ending with ``last4``."""
        last4 = str(last4)[-4:]
        try:
            return self._cards[last4]
        except KeyError:
            raise CardNotFoundError(last4) from None

    # -------------------------------------------------------------- lifecycle

    @property
    def client(self) -> TelegramClient:
        """The underlying Telethon client."""
        return self._client

    @property
    def is_running(self) -> bool:
        return self._running

    async def login(self, phone: Optional[str] = None) -> None:
        """Interactively authorize the session (asks for phone/code in the terminal).

        Run this once to create the ``.session`` file; afterwards :meth:`start`
        reuses it without prompting.
        """
        if phone:
            await self._client.start(phone=phone)
        else:
            await self._client.start()
        me = await self._client.get_me()
        logger.info("Session authorized as %s (id=%s)", getattr(me, "username", None), me.id)

    async def connect(self) -> None:
        """Connect and verify that the session is authorized."""
        try:
            if not self._client.is_connected():
                await self._client.connect()
            authorized = await self._client.is_user_authorized()
        except (AuthKeyUnregisteredError, AuthKeyDuplicatedError, UserDeactivatedBanError) as exc:
            raise SessionError(f"Telegram session is invalid: {exc}") from exc
        except SessionPasswordNeededError as exc:  # pragma: no cover - defensive
            raise SessionError("Two-step verification password required; run login()") from exc

        if not authorized:
            await self._client.disconnect()
            raise SessionError(
                f"Session {self.session_name!r} is not authorized. "
                "Call `await HumoAutoPay(...).login()` once to create it."
            )

        try:
            bot = await self._client.get_entity(self.bot_username)
        except (ValueError, TypeError) as exc:
            raise SessionError(f"Could not resolve bot {self.bot_username!r}: {exc}") from exc
        self._bot_id = bot.id
        logger.info("Connected; listening to %s (id=%s)", self.bot_username, self._bot_id)

    async def start(self, callback: Optional[PaymentCallback] = None, *, block: bool = True) -> None:
        """Start listening for payment notifications.

        :param callback: Function (sync or async) that receives each
            :class:`Transaction`. Optional if you only use
            :meth:`wait_for_payment`.
        :param block: If ``True`` (default) this coroutine runs until the client
            is disconnected. Pass ``False`` to return right after the listener
            is registered, which is convenient when running inside another
            framework's event loop (e.g. an aiogram bot).
        :raises SessionError: if the session is missing or unauthorized.
        """
        if self._running:
            raise RuntimeError("HumoAutoPay is already running")
        self._callback = callback
        await self.connect()

        self._client.add_event_handler(self._on_message, events.NewMessage(chats=self._bot_id))
        if self.process_edits:
            self._client.add_event_handler(
                self._on_message, events.MessageEdited(chats=self._bot_id)
            )
        self._running = True
        if not self._cards:
            logger.warning("No cards registered; payments to any card will be reported")
        logger.info("HumoAutoPay started, watching %d card(s)", len(self._cards))

        if block:
            try:
                await self._client.run_until_disconnected()
            finally:
                self._cleanup()

    async def stop(self) -> None:
        """Stop listening and disconnect from Telegram."""
        if self._client.is_connected():
            await self._client.disconnect()
        self._cleanup()
        logger.info("HumoAutoPay stopped")

    def _cleanup(self) -> None:
        if not self._running:
            return
        self._running = False
        self._client.remove_event_handler(self._on_message)
        for waiter in self._waiters:
            if not waiter.future.done():
                waiter.future.cancel()
        self._waiters.clear()

    async def __aenter__(self) -> "HumoAutoPay":
        await self.start(block=False)
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.stop()

    # --------------------------------------------------------------- waiting

    async def wait_for_payment(
        self,
        amount: AmountLike,
        card: Optional[CardLike] = None,
        timeout: Optional[float] = None,
    ) -> Transaction:
        """Wait until a payment of exactly ``amount`` arrives.

        This is the typical "pay exactly 50 017 UZS to card *1234" flow: give
        each customer a unique amount and await the matching transfer.

        :param amount: Exact amount expected.
        :param card: Restrict matching to this card (string, dict or
            :class:`Card`). Must be registered unless no cards are registered.
        :param timeout: Seconds to wait; ``None`` waits forever.
        :raises asyncio.TimeoutError: if nothing matches in time.
        :raises CardNotFoundError: if ``card`` is not registered.
        """
        if not self._running:
            raise ClientNotStartedError("Call start() before wait_for_payment()")

        last4: Optional[str] = None
        if card is not None:
            last4 = Card.coerce(card).last4
            if self._cards and last4 not in self._cards:
                raise CardNotFoundError(last4)

        loop = asyncio.get_running_loop()
        waiter = _Waiter(Decimal(str(amount)), last4, loop.create_future())
        self._waiters.append(waiter)
        logger.debug("Waiting for %s on card %s", waiter.amount, last4 or "any")
        try:
            return await asyncio.wait_for(asyncio.shield(waiter.future), timeout)
        finally:
            if waiter in self._waiters:
                self._waiters.remove(waiter)

    # -------------------------------------------------------------- handling

    async def _on_message(self, event: Any) -> None:
        message = event.message
        text = getattr(message, "raw_text", None) or getattr(message, "message", None)
        await self.process_text(text, message_id=getattr(message, "id", None))

    async def process_text(self, text: Optional[str], message_id: Optional[int] = None) -> Optional[Transaction]:
        """Parse a notification text and dispatch it if it is a valid payment.

        This is what the Telegram event handler calls internally; it is public
        so that messages from other sources (or tests) can be fed in manually.
        Returns the dispatched :class:`Transaction`, or ``None``.
        """
        if message_id is not None:
            if message_id in self._seen_set:
                logger.debug("Message %s already processed, skipping", message_id)
                return None
            if len(self._seen_ids) == self._seen_ids.maxlen:
                self._seen_set.discard(self._seen_ids[0])
            self._seen_ids.append(message_id)
            self._seen_set.add(message_id)

        parsed = parse_message(text)
        if parsed is None:
            logger.debug("Message %s is not a transaction notification", message_id)
            return None

        transaction = self._build_transaction(parsed, text or "", message_id)
        if transaction is None:
            return None

        logger.info(
            "Payment received: %s %s on %s (message %s)",
            transaction.amount,
            transaction.currency,
            transaction.card.masked,
            message_id,
        )
        self._resolve_waiters(transaction)
        await self._invoke_callback(transaction)
        return transaction

    def _build_transaction(
        self, parsed: ParsedNotification, text: str, message_id: Optional[int]
    ) -> Optional[Transaction]:
        if parsed.type is not TransactionType.CREDIT:
            logger.debug("Ignoring %s notification (%s)", parsed.type.value, parsed.amount)
            return None
        if parsed.card_last4 is None:
            logger.warning("Incoming payment without card number in message %s", message_id)
            return None

        card = self._cards.get(parsed.card_last4)
        if card is None:
            if self._cards:
                logger.debug("Ignoring payment to unregistered card *%s", parsed.card_last4)
                return None
            card = Card(parsed.card_last4)

        return Transaction(
            amount=parsed.amount,
            currency=parsed.currency,
            card=card,
            type=parsed.type,
            description=parsed.description,
            balance=parsed.balance,
            fee=parsed.fee,
            performed_at=parsed.performed_at,
            message_id=message_id,
            raw_text=text,
        )

    def _resolve_waiters(self, transaction: Transaction) -> None:
        for waiter in list(self._waiters):
            if waiter.future.done():
                continue
            if waiter.amount != transaction.amount:
                continue
            if waiter.last4 is not None and waiter.last4 != transaction.card.last4:
                continue
            waiter.future.set_result(transaction)
            self._waiters.remove(waiter)
            return  # one payment satisfies exactly one waiter

    async def _invoke_callback(self, transaction: Transaction) -> None:
        if self._callback is None:
            return
        try:
            result = self._callback(transaction)
            if inspect.isawaitable(result):
                await result
        except Exception:  # noqa: BLE001 - never let user code kill the listener
            logger.exception("Payment callback raised an exception")


__all__ = ["HumoAutoPay", "PaymentCallback", "DEFAULT_BOT_USERNAME"]
