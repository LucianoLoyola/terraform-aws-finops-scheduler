# Feature: aws-finops-scheduler, Property 8: Provisioning failure does not create an active rule
"""Task 8.9 — property test for provisioning-failure safety.

**Property 8: Provisioning failure does not create an active rule**
**Validates: Requirements 2.2**

At the scheduler-service level this asserts the precondition that makes the
end-to-end guarantee possible: if provisioning the EventBridge schedule fails on
create, :func:`services.scheduler_service.create_schedule` **propagates** the
failure as a :class:`~services.scheduler_service.ScheduleProvisioningError`
rather than swallowing it. Because the rules-CRUD caller (Task 8.11) provisions
*before* persisting, a propagated error means the rule is never persisted as
active. (The "not persisted" half is verified fully in Task 8.11.)

The scheduler client is a double whose ``create_schedule`` always raises a boto3
error, so we drive the failure path deterministically for any rule.
"""

from __future__ import annotations

import os

from botocore.exceptions import ClientError
from hypothesis import given, settings
from hypothesis import strategies as st

import pytest

from domain.rules import Rule
from services import scheduler_service
from services.scheduler_service import ScheduleProvisioningError

_TIMEZONES = st.sampled_from(["UTC", "America/New_York", "Europe/Madrid", "Asia/Tokyo"])
_rule_id = st.from_regex(r"[0-9a-f]{8}", fullmatch=True)
_hour = st.integers(min_value=0, max_value=23)
_minute = st.integers(min_value=0, max_value=59)


class _FailingScheduler:
    """Scheduler client double whose create_schedule always fails."""

    def __init__(self) -> None:
        self.create_calls = 0

    def create_schedule(self, **kwargs):
        self.create_calls += 1
        raise ClientError(
            {"Error": {"Code": "ValidationException", "Message": "boom"}},
            "CreateSchedule",
        )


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


@settings(max_examples=100, deadline=None)
@given(rule=_rule())
def test_create_propagates_provisioning_failure(rule: Rule) -> None:
    os.environ["SCHEDULER_TARGET_LAMBDA_ARN"] = "arn:aws:lambda:us-east-1:1:function:f"
    os.environ["SCHEDULER_ROLE_ARN"] = "arn:aws:iam::1:role/r"

    fake = _FailingScheduler()
    scheduler_service._client = fake  # install the failing double

    try:
        with pytest.raises(ScheduleProvisioningError) as excinfo:
            scheduler_service.create_schedule(rule)

        # The failure names the create operation and the intended schedule.
        assert excinfo.value.operation == "create"
        assert excinfo.value.schedule_name == scheduler_service.schedule_name_for(rule)
        # The provisioning was actually attempted (and failed).
        assert fake.create_calls == 1
    finally:
        scheduler_service.reset_client()
