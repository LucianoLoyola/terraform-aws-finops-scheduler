# Feature: aws-finops-scheduler, Property 2: Tag selector size bounds
"""Task 8.3 — property test for tag selector size bounds.

**Property 2: Tag selector size bounds**
**Validates: Requirements 5.1**

For any tag selector, rule validation accepts it if and only if it contains
between 1 and 50 key/value pairs inclusive. Selector sizes 0..51 are generated;
sizes 1..50 are accepted, sizes 0 and 51 are rejected naming ``tag_selector``.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from domain import rules
from domain.rules import RuleValidationError


def _rule_with_selector(selector: dict) -> dict:
    return {
        "action": "stop",
        "tag_selector": selector,
        "schedule_type": "preset",
        "preset": "everyday",
        "days": [],
        "time": "20:00",
        "timezone": "UTC",
        "exceptions": [],
    }


def _selector_of_size(n: int) -> dict:
    return {f"k{i}": f"v{i}" for i in range(n)}


@settings(max_examples=100, deadline=None)
@given(size=st.integers(min_value=0, max_value=51))
def test_selector_accepted_iff_between_1_and_50(size: int) -> None:
    rule = _rule_with_selector(_selector_of_size(size))

    if 1 <= size <= 50:
        rules.validate_rule(rule)  # must not raise
    else:
        with pytest.raises(RuleValidationError) as excinfo:
            rules.validate_rule(rule)
        assert excinfo.value.field == "tag_selector"
