"""Exception hierarchy for :mod:`humo_auto_pay`."""

from __future__ import annotations


class HumoAutoPayError(Exception):
    """Base class for every error raised by this library."""


class SessionError(HumoAutoPayError):
    """The Telegram session is missing, invalid or not authorized."""


class CardNotFoundError(HumoAutoPayError, LookupError):
    """A card was referenced that is not registered on the client."""

    def __init__(self, last4: str) -> None:
        self.last4 = last4
        super().__init__(f"No registered card ends with '{last4}'")


class InvalidCardError(HumoAutoPayError, ValueError):
    """A card definition could not be understood."""


class ClientNotStartedError(HumoAutoPayError, RuntimeError):
    """An operation requires :meth:`HumoAutoPay.start` to be running first."""


__all__ = [
    "HumoAutoPayError",
    "SessionError",
    "CardNotFoundError",
    "InvalidCardError",
    "ClientNotStartedError",
]
