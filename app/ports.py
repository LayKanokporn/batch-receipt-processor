"""The two outside systems, as interfaces. Real ones would be a web portal and a mail server."""
from __future__ import annotations

from typing import Protocol


class TransientError(Exception):
    """Worth retrying: timeout, busy server."""


class PermanentError(Exception):
    """Not worth retrying: the item does not exist or was refused."""


class Portal(Protocol):
    def login(self) -> None: ...
    def fetch_receipt(self, ref: str) -> bytes: ...
    def logout(self) -> None: ...


class Mailer(Protocol):
    def send(self, to: str, ref: str, pdf: bytes) -> None: ...
