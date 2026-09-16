# Feature: aws-finops-scheduler, Property 7: Schedule mirrors its rule
"""Task 8.8 — property test that a schedule mirrors its rule.

**Property 7: Schedule mirrors its rule**
**Validates: Requirements 2.1, 2.3, 2.5, 2.6, 2.8**

For any rule, the backing EventBridge Scheduler schedule SHALL, on **create** and
on **edit**, carry the rule's translated cron expression, the rule's IANA
timezone, and a target input equal to ``{"source":"scheduler","rule_id":<id>}``;
and on **delete** the schedule SHALL be removed. Exactly one schedule SHALL exist
per rule at all times.

The EventBridge Scheduler backend is faked with moto so the property is asserted
against what was actually provisioned, isolated from AWS. After each mutation we
read the schedule back and compare against the values derived directly from the
rule (cron via :func:`domain.schedule.preset_to_cron`, timezone, target input).
"""

from __future__ import annotations

import os

import boto3
from hypothesis import given, settings
from hypothesis import strategies as st
from moto import mock_aws

from domain import schedule
from domain.rules import Rule
from services import scheduler_service

_TARGET_LAMBDA = "arn:aws:lambda:us-east-1:123456789012:function:finops"
_ROLE_ARN = "arn:aws:iam::123456789012:role/finops-scheduler"

_WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]

# A small, valid pool of IANA timezones the rule can carry.
_TIMEZONES = st.sampled_from(
    ["UTC", "America/New_York", "Europe/Madrid", "Asia/Tokyo", "America/Sao_Paulo"]
)

_rule_id = st.from_regex(r"[0-9a-f]{8}", fullmatch=True)
_hour = st.integers(min_value=0, max_value=23)
_minute = st.integers(min_value=0, max_value=59)


@st.composite
def _preset_rule(draw) -> Rule:
    """Draw a valid preset-mode rule spanning all four preset shapes."""
    preset = draw(st.sampled_from(["everyday", "weekdays", "days_of_week", "days_of_month"]))
    days: list = []
    if preset == "days_of_week":
        days = draw(st.lists(st.sampled_from(_WEEKDAYS), min_size=1, max_size=7, unique=True))
    elif preset == "days_of_month":
        days = draw(st.lists(st.integers(min_value=1, max_value=31), min_size=1, max_size=10, unique=True))
    hour = draw(_hour)
    minute = draw(_minute)
    return Rule(
        rule_id=draw(_rule_id),
        name="r",
        action=draw(st.sampled_from(["start", "stop"])),
        tag_selector={"env": "dev"},
        schedule_type="preset",
        time=f"{hour:02d}:{minute:02d}",
        timezone=draw(_TIMEZONES),
        preset=preset,
        days=days,
    )


def _install_env_and_client():
    os.environ["SCHEDULER_TARGET_LAMBDA_ARN"] = _TARGET_LAMBDA
    os.environ["SCHEDULER_ROLE_ARN"] = _ROLE_ARN
    os.environ.pop("SCHEDULER_GROUP_NAME", None)
    scheduler_service.reset_client()
    return boto3.client("scheduler", region_name="us-east-1")


def _assert_mirrors(fetched: dict, rule: Rule) -> None:
    """Assert a fetched schedule reflects exactly the rule's cron/tz/target."""
    assert fetched["ScheduleExpression"] == schedule.preset_to_cron(rule)
    assert fetched["ScheduleExpressionTimezone"] == rule.timezone
    assert fetched["Target"]["Input"] == scheduler_service.target_input_for(rule)


@settings(max_examples=100, deadline=None)
@given(rule=_preset_rule(), edited=_preset_rule())
def test_schedule_mirrors_rule_on_create_edit_and_delete(
    rule: Rule, edited: Rule
) -> None:
    # Keep the same identity across the edit so it is the *same* schedule.
    edited.rule_id = rule.rule_id

    with mock_aws():
        client = _install_env_and_client()
        name = scheduler_service.schedule_name_for(rule)

        # --- create: exactly one schedule, mirroring the rule (Req 2.1, 2.3, 2.8)
        scheduler_service.create_schedule(rule)
        assert rule.scheduler_name == name
        names = [s["Name"] for s in client.list_schedules()["Schedules"]]
        assert names == [name]  # exactly one, deterministic name
        _assert_mirrors(client.get_schedule(Name=name), rule)

        # --- edit: schedule converges to the edited rule (Req 2.5)
        scheduler_service.update_schedule(edited)
        names = [s["Name"] for s in client.list_schedules()["Schedules"]]
        assert names == [name]  # still exactly one schedule
        _assert_mirrors(client.get_schedule(Name=name), edited)

        # --- delete: schedule removed (Req 2.6)
        scheduler_service.delete_schedule(rule)
        assert client.list_schedules()["Schedules"] == []

    scheduler_service.reset_client()
