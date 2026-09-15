# Feature: aws-finops-scheduler, Property 4: Custom cron validity gate
"""Task 8.5 — property test for the custom cron validity gate.

**Property 4: Custom cron validity gate**
**Validates: Requirements 1.3, 1.9**

For any expression supplied in custom mode, a rule is accepted only if the
expression is a valid cron expression; otherwise it is rejected with a cron
error (naming ``cron_expr``) and no external state is mutated. Both the reusable
:func:`domain.schedule.is_valid_cron` gate and :func:`domain.rules.validate_rule`
in custom mode are exercised.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from domain import rules, schedule
from domain.rules import RuleValidationError


def _rule_with_cron(expr) -> dict:
    return {
        "action": "stop",
        "tag_selector": {"env": "dev"},
        "schedule_type": "cron",
        "cron_expr": expr,
        "time": "20:00",
        "timezone": "UTC",
        "exceptions": [],
    }


@st.composite
def _valid_cron(draw) -> str:
    """Generate a structurally-valid EventBridge Scheduler cron expression."""
    minute = draw(st.integers(min_value=0, max_value=59))
    hour = draw(st.integers(min_value=0, max_value=23))
    use_dow = draw(st.booleans())
    if use_dow:
        dom = "?"
        dow = draw(
            st.sampled_from(["MON-FRI", "MON,WED,FRI", "SUN", "1,3,5", "*"])
        )
    else:
        dom = draw(st.sampled_from(["1", "1,15", "15", "*", "1-5"]))
        dow = "?"
    return f"cron({minute} {hour} {dom} * {dow} *)"


@settings(max_examples=100, deadline=None)
@given(expr=_valid_cron())
def test_valid_cron_is_accepted(expr: str) -> None:
    assert schedule.is_valid_cron(expr) is True
    rules.validate_rule(_rule_with_cron(expr))  # must not raise


# Arbitrary / malformed cron candidates.
_arbitrary_cron = st.one_of(
    st.text(max_size=40),
    st.sampled_from(
        [
            "",
            "cron()",
            "cron(0 20 * * * *)",   # neither DOM nor DOW is '?'
            "cron(0 20 ? * ? *)",   # both DOM and DOW are '?'
            "cron(60 20 * * ? *)",  # minute out of range
            "cron(0 24 * * ? *)",   # hour out of range
            "cron(0 20 * * ?)",     # too few fields
            "0 20 * * ? *",         # missing cron() wrapper
            "cron(0 20 32 * ? *)",  # day-of-month out of range
        ]
    ),
)


@settings(max_examples=100, deadline=None)
@given(expr=_arbitrary_cron)
def test_invalid_cron_is_rejected(expr: str) -> None:
    if schedule.is_valid_cron(expr):
        return
    with pytest.raises(RuleValidationError) as excinfo:
        rules.validate_rule(_rule_with_cron(expr))
    assert excinfo.value.field == "cron_expr"
