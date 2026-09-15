# Feature: aws-finops-scheduler, Property 3: Timezone validity gate
"""Task 8.4 — property test for the timezone validity gate.

**Property 3: Timezone validity gate**
**Validates: Requirements 1.8, 2.4**

For any string, rule create/edit (and, by extension, schedule provisioning)
accept it only if it is a valid IANA timezone identifier; otherwise the
operation is rejected with a timezone error and no external state is mutated.
Both the reusable :func:`domain.schedule.is_valid_timezone` gate and
:func:`domain.rules.validate_rule` are exercised.
"""

from __future__ import annotations

from zoneinfo import available_timezones

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from domain import rules, schedule
from domain.rules import RuleValidationError

_VALID_TZS = sorted(available_timezones())


def _rule_with_tz(tz) -> dict:
    return {
        "action": "stop",
        "tag_selector": {"env": "dev"},
        "schedule_type": "preset",
        "preset": "everyday",
        "days": [],
        "time": "20:00",
        "timezone": tz,
        "exceptions": [],
    }


@settings(max_examples=100, deadline=None)
@given(tz=st.sampled_from(_VALID_TZS))
def test_valid_timezones_are_accepted(tz: str) -> None:
    assert schedule.is_valid_timezone(tz) is True
    rules.validate_rule(_rule_with_tz(tz))  # must not raise


# Arbitrary strings, overwhelmingly not valid IANA identifiers.
_arbitrary_tz = st.one_of(
    st.text(max_size=30),
    st.sampled_from(["", "Not/AZone", "Mars/Phobos", "utc", "GMT+25", "Europe/Nowhere"]),
)


@settings(max_examples=100, deadline=None)
@given(tz=_arbitrary_tz)
def test_invalid_timezones_are_rejected(tz: str) -> None:
    # Only assert on strings the gate deems invalid (Hypothesis may draw a valid one).
    if schedule.is_valid_timezone(tz):
        return
    with pytest.raises(RuleValidationError) as excinfo:
        rules.validate_rule(_rule_with_tz(tz))
    assert excinfo.value.field == "timezone"
