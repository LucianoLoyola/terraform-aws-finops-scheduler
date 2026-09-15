# Feature: aws-finops-scheduler, Property 9: Delete is idempotent w.r.t. a missing schedule
"""Task 8.10 — property test for idempotent delete.

**Property 9: Delete is idempotent w.r.t. a missing schedule**
**Validates: Requirements 2.7**

For any rule whose EventBridge schedule is already absent, deleting it completes
without raising: the underlying ``ResourceNotFoundException`` is swallowed so the
overall rule deletion can proceed (Req 2.7). This is asserted both against a
never-created schedule and against a delete-then-delete-again sequence, using a
moto-backed Scheduler so the not-found behavior is real.
"""

from __future__ import annotations

import os

import boto3
from hypothesis import given, settings
from hypothesis import strategies as st
from moto import mock_aws

from domain.rules import Rule
from services import scheduler_service

_TIMEZONES = st.sampled_from(["UTC", "America/New_York", "Europe/Madrid", "Asia/Tokyo"])
_rule_id = st.from_regex(r"[0-9a-f]{8}", fullmatch=True)
_hour = st.integers(min_value=0, max_value=23)
_minute = st.integers(min_value=0, max_value=59)


@st.composite
def _rule(draw) -> Rule:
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
        preset="everyday",
    )


def _install_env_and_client():
    os.environ["SCHEDULER_TARGET_LAMBDA_ARN"] = "arn:aws:lambda:us-east-1:1:function:f"
    os.environ["SCHEDULER_ROLE_ARN"] = "arn:aws:iam::1:role/r"
    os.environ.pop("SCHEDULER_GROUP_NAME", None)
    scheduler_service.reset_client()
    return boto3.client("scheduler", region_name="us-east-1")


@settings(max_examples=100, deadline=None)
@given(rule=_rule())
def test_delete_absent_schedule_succeeds(rule: Rule) -> None:
    with mock_aws():
        client = _install_env_and_client()

        # Deleting a schedule that was never created completes without error.
        scheduler_service.delete_schedule(rule)
        assert client.list_schedules()["Schedules"] == []

        # And deleting again after a create+delete is still idempotent.
        scheduler_service.create_schedule(rule)
        scheduler_service.delete_schedule(rule)
        scheduler_service.delete_schedule(rule)
        assert client.list_schedules()["Schedules"] == []

    scheduler_service.reset_client()
