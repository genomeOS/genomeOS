"""Process-local call budget for the published-map assistant; map assistant design §7.

Claim: a single Cloud Run instance (§7.5) can hold the $25-a-month cap without a database.
Acceptance: tests/test_chat_limits.py — the day's budget, the per-address day cap, the burst
limits, the restart seed and its fail-closed behaviour.

The per-minute limits only bound bursts; the *daily* budget is what holds the cap (§7.3). Because
the service scales to zero, a new process must not start the day again at zero spend (§7.7), so the
budget seeds the day from the project's Gemini token count (Cloud Monitoring, read-only) and counts
its own calls on top of the reading taken when it started. When that read fails the interval fails
closed: calls are refused rather than served against a budget that has silently reset.

No request content, question text or session identifier is stored here; the per-session and
per-address counters hold only this UTC day's counts.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

#: Smallest token total a served call can have: the fixed instruction and schema, the bounded
#: catalog and one output at ``maxOutputTokens`` (design §7.1). Dividing the day's tokens by the
#: smallest call never understates how many calls, and so how much spend, the project has had.
SEED_TOKENS_PER_CALL = 3_764


class BudgetRefused(RuntimeError):
    """A limit refused this call. The message is safe to show a visitor."""


@dataclass(frozen=True)
class CallLimits:
    """Design §7.2's table, with §7.3's daily budget for ``gemini-3.1-flash-lite``."""

    concurrent: int = 2
    per_minute: int = 4
    per_minute_address: int = 4
    per_minute_session: int = 3
    per_day: int = 200
    per_day_address: int = 66
    #: How often the day's spend is re-read from the token metric.
    seed_refresh_seconds: int = 300
    seed_tokens_per_call: int = SEED_TOKENS_PER_CALL


class CallBudget:
    """§7.2's limits over one process. ``seed`` reads a UTC day's project token count."""

    def __init__(
        self,
        limits: CallLimits,
        *,
        seed: Callable[[date], int] | None = None,
        clock: Callable[[], float] = time.time,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.limits = limits
        self._seed = seed
        self._clock = clock
        self._on_event = on_event
        # ``admit`` reads the token metric, so the HTTP adapter runs it in a worker thread;
        # the lock keeps the counters consistent across those threads.
        self._lock = threading.Lock()
        self._recent: deque[tuple[float, str, str]] = deque()
        self._active = 0
        self._day: date | None = None
        self._calls = 0
        self._by_address: dict[str, int] = {}
        self._base = 0
        self._latest = 0
        self._seed_ok = seed is None
        self._seed_at: float | None = None

    def _start_day(self, day: date) -> None:
        self._day = day
        self._calls = 0
        self._by_address = {}
        self._base = 0
        self._latest = 0
        self._seed_ok = self._seed is None
        self._seed_at = None

    def _reseed(self, now: float, day: date) -> None:
        """Re-read the day's tokens when the interval has passed, or after a failed read."""
        if self._seed is None:
            return
        fresh = self._seed_at is not None and now - self._seed_at < self.limits.seed_refresh_seconds
        if fresh and self._seed_ok:
            return
        self._seed_at = now
        try:
            tokens = self._seed(day)
        except Exception:  # noqa: BLE001 — the reason is logged, never shown or re-raised.
            self._seed_ok = False
            self._event({"event": "budget_seed_failed", "day": day.isoformat()})
            return
        calls = math.ceil(max(tokens, 0) / self.limits.seed_tokens_per_call)
        if not self._seed_ok or self._latest == 0:
            # The first good read of the day (or after a failure) is the spend this process did
            # not make; its own calls count on top of it.
            self._base = max(self._base, calls)
        self._latest = max(self._latest, calls)
        self._seed_ok = True

    def _event(self, payload: dict[str, Any]) -> None:
        if self._on_event is not None:
            self._on_event(payload)

    @property
    def spent_today(self) -> int:
        """Calls charged against the day: this process's own, on top of the seeded spend."""
        return max(self._latest, self._base + self._calls)

    def admit(self, address: str, session: str) -> None:
        """Charge one call, or raise ``BudgetRefused``. Pair every admission with ``release``."""
        with self._lock:
            self._admit(address, session)

    def _admit(self, address: str, session: str) -> None:
        now = self._clock()
        day = datetime.fromtimestamp(now, UTC).date()
        if day != self._day:
            self._start_day(day)
        self._reseed(now, day)
        if not self._seed_ok:
            raise BudgetRefused("Assistant budget is unavailable; try again later")
        while self._recent and now - self._recent[0][0] >= 60:
            self._recent.popleft()
        if self._active >= self.limits.concurrent:
            raise BudgetRefused("Too many assistant requests at once; try again shortly")
        if self.spent_today >= self.limits.per_day:
            raise BudgetRefused("The assistant's budget for the day is spent; try again tomorrow")
        if self._by_address.get(address, 0) >= self.limits.per_day_address:
            raise BudgetRefused("This address has used its assistant budget for the day")
        if len(self._recent) >= self.limits.per_minute:
            raise BudgetRefused("The assistant is busy this minute; try again shortly")
        if sum(item[1] == address for item in self._recent) >= self.limits.per_minute_address:
            raise BudgetRefused("This address has reached its requests a minute; try again shortly")
        if sum(item[2] == session for item in self._recent) >= self.limits.per_minute_session:
            raise BudgetRefused("This session has reached its requests a minute; try again shortly")
        self._recent.append((now, address, session))
        self._calls += 1
        self._by_address[address] = self._by_address.get(address, 0) + 1
        self._active += 1

    def release(self) -> None:
        with self._lock:
            self._active = max(0, self._active - 1)
