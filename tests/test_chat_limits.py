"""Call-budget acceptance for the map assistant; design §7.2, §7.3 and §7.7.

The daily budget is what holds the $25 cap, so it must survive a scale-to-zero restart:
a new process seeds the day's spend from the project's Gemini token count rather than
starting again at zero, and refuses calls for the interval when that read fails.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from genomeos.chat.limits import BudgetRefused, CallBudget, CallLimits

DAY = datetime(2027, 3, 4, 12, 0, tzinfo=UTC).timestamp()


def budget(**changes):
    now = [changes.pop("start", DAY)]
    limits = CallLimits(**changes)
    return CallBudget(limits, clock=lambda: now[0]), now


def spend(instance, count, address="203.0.113.7", session="session-a"):
    for _ in range(count):
        instance.admit(address, session)
        instance.release()


def spend_from_many_addresses(instance, count):
    """Enough separate addresses that only the day's overall budget can refuse a call."""
    for index in range(count):
        instance.admit(f"203.0.113.{index % 200}", f"session-{index}")
        instance.release()


def test_defaults_match_the_design_table():
    limits = CallLimits()
    assert (limits.concurrent, limits.per_minute, limits.per_minute_address) == (2, 4, 4)
    assert (limits.per_minute_session, limits.per_day, limits.per_day_address) == (3, 200, 66)


def test_the_daily_budget_is_the_cap_and_rolls_over_at_midnight_utc():
    instance, now = budget(per_minute=1000, per_minute_address=1000, per_minute_session=1000)
    spend_from_many_addresses(instance, 200)
    with pytest.raises(BudgetRefused, match="day"):
        instance.admit("203.0.113.254", "session-fresh")
    now[0] += 12 * 60 * 60  # the next UTC day starts
    spend(instance, 1)


def test_one_address_cannot_spend_the_whole_day_even_with_fresh_sessions():
    instance, _ = budget(per_minute=1000, per_minute_address=1000, per_minute_session=1000)
    for index in range(66):
        instance.admit("203.0.113.7", f"session-{index}")
        instance.release()
    with pytest.raises(BudgetRefused, match="address"):
        instance.admit("203.0.113.7", "session-fresh")
    instance.admit("198.51.100.4", "session-other")


def test_per_minute_and_concurrency_limits_bound_bursts():
    instance, now = budget()
    spend(instance, 3, session="session-a")
    with pytest.raises(BudgetRefused, match="session"):
        instance.admit("203.0.113.7", "session-a")
    spend(instance, 1, session="session-b")
    with pytest.raises(BudgetRefused, match="minute"):
        instance.admit("198.51.100.4", "session-c")
    now[0] += 61
    instance.admit("203.0.113.7", "session-a")
    instance.admit("203.0.113.7", "session-a")
    with pytest.raises(BudgetRefused, match="at once"):
        instance.admit("198.51.100.4", "session-b")
    instance.release()
    instance.admit("198.51.100.4", "session-b")


def test_a_restart_seeds_the_day_from_the_token_metric_instead_of_zero():
    now = [DAY]
    reads: list = []

    def tokens(day):
        reads.append(day)
        return 199 * CallLimits().seed_tokens_per_call

    instance = CallBudget(
        CallLimits(per_minute=1000, per_minute_address=1000, per_minute_session=1000),
        seed=tokens,
        clock=lambda: now[0],
    )
    spend(instance, 1)
    with pytest.raises(BudgetRefused, match="day"):
        instance.admit("203.0.113.7", "session-a")
    assert reads == [datetime.fromtimestamp(DAY, UTC).date()]


def test_a_failed_metric_read_fails_closed_without_discarding_local_spend():
    now = [DAY]
    answers: list = [RuntimeError("monitoring unavailable"), 0]
    records: list = []

    def tokens(_day):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    instance = CallBudget(
        CallLimits(per_day=3, per_minute=1000, per_minute_address=1000, per_minute_session=1000),
        seed=tokens,
        clock=lambda: now[0],
        on_event=records.append,
    )
    with pytest.raises(BudgetRefused, match="unavailable"):
        instance.admit("203.0.113.7", "session-a")
    assert records and records[0]["event"] == "budget_seed_failed"
    assert "monitoring unavailable" not in str(records[0])
    now[0] += CallLimits().seed_refresh_seconds
    spend(instance, 3)  # the metric reads 0; the local count still holds the day's spend
    with pytest.raises(BudgetRefused, match="day"):
        instance.admit("203.0.113.7", "session-a")
