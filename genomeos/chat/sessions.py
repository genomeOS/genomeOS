"""Stateless anonymous browser credentials; Atlas design §16.

Claim: visitors have separate identities without a login or a server conversation store.
Acceptance: stable browser cookies, distinct profiles, expiry and tampering refusal.
Interface: issue/read/proof over a signed opaque cookie; the HTTP adapter owns transport.
Assumptions: possession of the cookie identifies a browser profile, not a person. Tabs
share that identity but keep separate transcripts. Security entropy is cryptographic,
never seeded by the scientific random-number generator. No database or file access.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

SESSION_LIFETIME_SECONDS = 24 * 60 * 60
#: The signing key's least acceptable length in decoded bytes (map assistant design §10 item 7).
MIN_SECRET_BYTES = 32
COOKIE_PATTERN = re.compile(r"v1\.([a-f0-9]{64})\.([0-9]{1,12})\.([a-f0-9]{64})")


def decode_secret(value: str) -> bytes:
    """``ATLAS_CHAT_SESSION_SECRET`` as bytes: unpadded base64url of at least 32 random bytes.

    Requiring an encoding, rather than any 32 characters, is what makes the length a statement
    about entropy: ``"a" * 32`` is 32 characters but only 24 decoded bytes of a key with none.
    """
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value or ""):
        raise ValueError("The chat session signing secret must be unpadded base64url")
    try:
        decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, ValueError) as error:
        raise ValueError("The chat session signing secret must be unpadded base64url") from error
    if len(decoded) < MIN_SECRET_BYTES:
        raise ValueError(
            f"The chat session signing secret must decode to at least {MIN_SECRET_BYTES} bytes"
        )
    return decoded


@dataclass(frozen=True, repr=False)
class BrowserSession:
    identifier: str
    cookie: str
    expires_at: int
    csrf_token: str


class BrowserSessions:
    def __init__(self, secret: bytes, clock: Callable[[], float] = time.time) -> None:
        if len(secret) < 32:
            raise ValueError("The chat session signing secret must contain at least 32 bytes")
        self._secret = secret
        self._clock = clock

    def _mac(self, purpose: str, value: str) -> str:
        return hmac.new(self._secret, f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()

    def _credentials(self, identifier: str, issued_at: int, cookie: str) -> BrowserSession:
        return BrowserSession(
            identifier, cookie, issued_at + SESSION_LIFETIME_SECONDS, self._mac("csrf", cookie)
        )

    def issue(self) -> BrowserSession:
        identifier = secrets.token_hex(32)
        issued_at = int(self._clock())
        payload = f"v1.{identifier}.{issued_at}"
        cookie = f"{payload}.{self._mac('cookie', payload)}"
        return self._credentials(identifier, issued_at, cookie)

    def read(self, cookie: str | None) -> BrowserSession:
        match = COOKIE_PATTERN.fullmatch(cookie or "")
        if not match:
            raise ValueError("A valid browser session is required")
        identifier, timestamp, signature = match.groups()
        issued_at = int(timestamp)
        payload = f"v1.{identifier}.{timestamp}"
        if not hmac.compare_digest(signature, self._mac("cookie", payload)):
            raise ValueError("A valid browser session is required")
        now = int(self._clock())
        if issued_at > now or now >= issued_at + SESSION_LIFETIME_SECONDS:
            raise ValueError("Browser session expired")
        return self._credentials(identifier, issued_at, cookie)

    @staticmethod
    def check_proof(session: BrowserSession, token: str | None) -> bool:
        return bool(
            token and re.fullmatch(r"[a-f0-9]{64}", token) and hmac.compare_digest(session.csrf_token, token)
        )
