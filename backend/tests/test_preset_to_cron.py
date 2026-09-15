# Feature: aws-finops-scheduler, Property 6: Preset-to-cron translation correctness
"""Task 8.6 — property test for preset→cron translation.

**Property 6: Preset-to-cron translation correctness**
**Validates: Requirements 1.11, 2.3**

For any preset and valid parameters, :func:`domain.schedule.preset_to_cron`
produces a cron expression that (a) uses the rule's minute and hour, (b) sets
exactly one of day-of-month / day-of-week to ``?``, and (c) enumerates exactly
the configured weekday tokens or month-day values.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from domain import schedule

_WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


def _rule(preset: str, hour: int, minute: int, days: list) -> dict:
    return {
        "schedule_type": "preset",
        "preset": preset,
        "time": f"{hour:02d}:{minute:02d}",
        "days": days,
    }


def _parse(expr: str) -> list[str]:
    assert expr.startswith("cron(") and expr.endswith(")")
    return expr[len("cron("):-1].split()


def _assert_common(fields: list[str], minute: int, hour: int) -> None:
    assert len(fields) == 6
    # (a) minute and hour are used.
    assert fields[0] == str(minute)
    assert fields[1] == str(hour)
    # (b) exactly one of DOM (index 2) / DOW (index 4) is '?'.
    assert (fields[2] == "?") ^ (fields[4] == "?")


@settings(max_examples=100, deadline=None)
@given(
    hour=st.integers(min_value=0, max_value=23),
    minute=st.integers(min_value=0, max_value=59),
)
def test_everyday(hour: int, minute: int) -> None:
    fields = _parse(schedule.preset_to_cron(_rule("everyday", hour, minute, [])))
    _assert_common(fields, minute, hour)
    assert fields[2] == "*"
    assert fields[4] == "?"


@settings(max_examples=100, deadline=None)
@given(
    hour=st.integers(min_value=0, max_value=23),
    minute=st.integers(min_value=0, max_value=59),
)
def test_weekdays(hour: int, minute: int) -> None:
    fields = _parse(schedule.preset_to_cron(_rule("weekdays", hour, minute, [])))
    _assert_common(fields, minute, hour)
    assert fields[2] == "?"
    assert fields[4] == "MON-FRI"


@settings(max_examples=100, deadline=None)
@given(
    hour=st.integers(min_value=0, max_value=23),
    minute=st.integers(min_value=0, max_value=59),
    days=st.lists(st.sampled_from(_WEEKDAYS), min_size=1, max_size=7, unique=True),
)
def test_days_of_week_enumerates_exactly(hour: int, minute: int, days: list) -> None:
    fields = _parse(schedule.preset_to_cron(_rule("days_of_week", hour, minute, days)))
    _assert_common(fields, minute, hour)
    assert fields[2] == "?"
    # (c) enumerates exactly the configured weekday tokens (order canonical).
    produced = fields[4].split(",")
    assert set(produced) == set(days)
    assert len(produced) == len(set(days))


@settings(max_examples=100, deadline=None)
@given(
    hour=st.integers(min_value=0, max_value=23),
    minute=st.integers(min_value=0, max_value=59),
    days=st.lists(st.integers(min_value=1, max_value=31), min_size=1, max_size=15, unique=True),
)
def test_days_of_month_enumerates_exactly(hour: int, minute: int, days: list) -> None:
    fields = _parse(schedule.preset_to_cron(_rule("days_of_month", hour, minute, days)))
    _assert_common(fields, minute, hour)
    assert fields[4] == "?"
    # (c) enumerates exactly the configured month-day values.
    produced = [int(x) for x in fields[2].split(",")]
    assert set(produced) == set(days)
    assert len(produced) == len(set(days))
