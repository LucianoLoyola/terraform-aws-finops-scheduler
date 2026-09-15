# Feature: aws-finops-scheduler, Property 1: Rule validation accepts valid rules and rejects a single invalid field naming it
"""Task 8.2 — property test for rule validation.

**Property 1: Rule validation accepts valid rules and rejects a single invalid
field naming it**
**Validates: Requirements 1.2, 1.4, 1.5, 1.10**

For any rule whose every field is valid, :func:`domain.rules.validate_rule`
accepts it; and for any such rule perturbed on exactly one field to be missing
or out of range, validation rejects it, names the offending field, and mutates
no external state (validation is read-only).
"""

from __future__ import annotations

import copy

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from domain import rules
from domain.rules import RuleValidationError

_WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
_TIMEZONES = ["UTC", "Europe/Madrid", "America/New_York", "Asia/Tokyo"]


@st.composite
def _valid_rule(draw) -> dict:
    """Generate a fully-valid rule as a request-shaped mapping."""
    hour = draw(st.integers(min_value=0, max_value=23))
    minute = draw(st.integers(min_value=0, max_value=59))
    selector = draw(
        st.dictionaries(
            st.sampled_from(["env", "team", "tier", "app"]),
            st.sampled_from(["dev", "prod", "web", "db"]),
            min_size=1,
            max_size=4,
        )
    )
    exceptions = draw(
        st.lists(
            st.dates().map(lambda d: d.isoformat()), min_size=0, max_size=5
        )
    )
    base = {
        "action": draw(st.sampled_from(["start", "stop"])),
        "tag_selector": selector,
        "time": f"{hour:02d}:{minute:02d}",
        "timezone": draw(st.sampled_from(_TIMEZONES)),
        "exceptions": exceptions,
    }
    preset = draw(st.sampled_from(["everyday", "weekdays", "days_of_week", "days_of_month"]))
    base["schedule_type"] = "preset"
    base["preset"] = preset
    if preset == "days_of_week":
        base["days"] = draw(
            st.lists(st.sampled_from(_WEEKDAYS), min_size=1, max_size=7, unique=True)
        )
    elif preset == "days_of_month":
        base["days"] = draw(
            st.lists(st.integers(min_value=1, max_value=31), min_size=1, max_size=10, unique=True)
        )
    else:
        base["days"] = []
    return base


@settings(max_examples=100, deadline=None)
@given(rule=_valid_rule())
def test_valid_rules_are_accepted(rule: dict) -> None:
    # Must not raise.
    rules.validate_rule(rule)


# Single-field perturbations. Each maps a field name -> a bad value.
_PERTURBATIONS = {
    "action": st.one_of(st.none(), st.sampled_from(["begin", "halt", ""]), st.integers()),
    "time": st.sampled_from(["24:00", "12:60", "8:5:0", "notatime", "", "-1:00"]),
    "timezone": st.sampled_from(["Not/AZone", "Mars/Phobos", "", "Europe/Nowhere"]),
    "tag_selector": st.one_of(st.just({}), st.none(), st.just("env=dev")),
}


@settings(max_examples=100, deadline=None)
@given(rule=_valid_rule(), data=st.data())
def test_single_field_perturbation_is_rejected_and_names_field(rule: dict, data) -> None:
    field = data.draw(st.sampled_from(sorted(_PERTURBATIONS)))
    bad_value = data.draw(_PERTURBATIONS[field])

    original = copy.deepcopy(rule)
    perturbed = copy.deepcopy(rule)
    if bad_value is None:
        perturbed.pop(field, None)
    else:
        perturbed[field] = bad_value

    with pytest.raises(RuleValidationError) as excinfo:
        rules.validate_rule(perturbed)

    # The error names the offending field.
    assert excinfo.value.field == field
    # Validation left the original rule mapping unmodified (read-only).
    assert rule == original
