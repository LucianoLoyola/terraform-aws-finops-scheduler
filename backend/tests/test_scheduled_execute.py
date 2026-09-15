"""Tasks 8.14–8.16 — tests for the scheduled-execution handler (``execute_rule``).

Covers:
- **Property 10** (8.14): exception dates are skipped in the rule's timezone (Req 3.2).
- **Property 11** (8.15): a missing rule at execution is skipped (Req 3.9).
- Integration (8.16): a slow/failed rule load records a ``failed`` outcome (Req 3.1).

All AWS I/O is faked with moto (``history``/``config`` tables) or an injected
provider double, and every test drives the real
:func:`services.scheduled_executor.execute_rule`.
"""

from __future__ import annotations

import datetime as dt

import boto3
from hypothesis import given, settings
from hypothesis import strategies as st
from moto import mock_aws

from repositories import dynamo, history_repo
from services import scheduled_executor
from services.scheduled_executor import execute_rule

REGION = "us-east-1"


# --- helpers ----------------------------------------------------------------


def _create_history_table(name: str = "history") -> None:
    boto3.client("dynamodb", region_name=REGION).create_table(
        TableName=name,
        AttributeDefinitions=[
            {"AttributeName": "event_id", "AttributeType": "S"},
            {"AttributeName": history_repo.RECENCY_PK_ATTR, "AttributeType": "S"},
            {"AttributeName": history_repo.RECENCY_SK_ATTR, "AttributeType": "S"},
        ],
        KeySchema=[{"AttributeName": "event_id", "KeyType": "HASH"}],
        GlobalSecondaryIndexes=[
            {
                "IndexName": history_repo.RECENCY_INDEX,
                "KeySchema": [
                    {"AttributeName": history_repo.RECENCY_PK_ATTR, "KeyType": "HASH"},
                    {"AttributeName": history_repo.RECENCY_SK_ATTR, "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        BillingMode="PAY_PER_REQUEST",
    )


def _create_config_table(name: str = "config") -> None:
    boto3.client("dynamodb", region_name=REGION).create_table(
        TableName=name,
        AttributeDefinitions=[{"AttributeName": "key", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "key", "KeyType": "HASH"}],
        BillingMode="PAY_PER_REQUEST",
    )


class _RecordingProvider:
    """Provider double: resolve returns a fixed set; start/stop must not run
    when the executor is expected to skip."""

    resource_type = "ec2"

    def __init__(self, resolved=None, forbid_actions=False):
        self._resolved = resolved or []
        self._forbid = forbid_actions
        self.start_calls: list[list[str]] = []
        self.stop_calls: list[list[str]] = []

    def resolve(self, tag_selector):
        return list(self._resolved)

    def start(self, resource_ids):
        if self._forbid:
            raise AssertionError("start must not be invoked")
        self.start_calls.append(list(resource_ids))
        from domain.history import ActionResult

        return [ActionResult(instance_id=i, result="started") for i in resource_ids]

    def stop(self, resource_ids):
        if self._forbid:
            raise AssertionError("stop must not be invoked")
        self.stop_calls.append(list(resource_ids))
        from domain.history import ActionResult

        return [ActionResult(instance_id=i, result="stopped") for i in resource_ids]


# --- 8.14 / Property 10: exception dates skipped in the rule's timezone ------
# Feature: aws-finops-scheduler, Property 10: Exception dates are skipped in the rule's timezone


@settings(max_examples=50, deadline=None)
@given(
    action=st.sampled_from(["start", "stop"]),
    tz=st.sampled_from(["UTC", "America/New_York", "Europe/Madrid", "Asia/Tokyo"]),
    # A reference instant somewhere in a broad range; the rule's exception list
    # is set to *that day in the rule tz*, so it must always be skipped.
    epoch=st.integers(min_value=1_600_000_000, max_value=1_900_000_000),
)
def test_exception_date_is_skipped(action: str, tz: str, epoch: int) -> None:
    from zoneinfo import ZoneInfo

    reference = dt.datetime.fromtimestamp(epoch, tz=dt.timezone.utc)
    today_in_tz = reference.astimezone(ZoneInfo(tz)).date().isoformat()

    rule = {
        "rule_id": "r-exc",
        "action": action,
        "tag_selector": {"env": "dev"},
        "timezone": tz,
        "exceptions": [today_in_tz],
        "resource_type": "ec2",
    }

    with mock_aws():
        dynamo.reset_clients()
        _create_history_table()
        _create_config_table()

        # Patch rules_repo.get to return our rule (no rules table needed).
        import repositories.rules_repo as rules_repo

        original_get = rules_repo.get
        rules_repo.get = lambda rid: rule if rid == "r-exc" else None
        provider = _RecordingProvider(resolved=["i-1"], forbid_actions=True)
        try:
            outcome = execute_rule(
                "r-exc", now=reference, provider=provider
            )
        finally:
            rules_repo.get = original_get

        # Skipped: no start/stop invoked, skipped outcome recorded (Req 3.2).
        assert outcome.disposition == "skipped"
        assert provider.start_calls == []
        assert provider.stop_calls == []
        events = history_repo.list_events()
        assert len(events) == 1
        assert events[0]["instances"][0]["result"] == "skipped"

    dynamo.reset_clients()


# --- 8.15 / Property 11: missing rule at execution is skipped ----------------
# Feature: aws-finops-scheduler, Property 11: Missing rule at execution is skipped


@settings(max_examples=50, deadline=None)
@given(rule_id=st.text(min_size=1, max_size=40))
def test_missing_rule_is_skipped(rule_id: str) -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_history_table()
        _create_config_table()

        import repositories.rules_repo as rules_repo

        original_get = rules_repo.get
        rules_repo.get = lambda rid: None  # rule does not exist
        provider = _RecordingProvider(resolved=["i-1"], forbid_actions=True)
        try:
            outcome = execute_rule(rule_id, provider=provider)
        finally:
            rules_repo.get = original_get

        assert outcome.disposition == "skipped"
        assert provider.start_calls == []
        assert provider.stop_calls == []
        events = history_repo.list_events()
        assert len(events) == 1
        assert events[0]["instances"][0]["result"] == "skipped"

    dynamo.reset_clients()


# --- 8.16 / integration: slow rule load records a failed outcome (Req 3.1) ---


def test_slow_rule_load_records_failed_outcome() -> None:
    import time as _time

    with mock_aws():
        dynamo.reset_clients()
        _create_history_table()
        _create_config_table()

        import repositories.rules_repo as rules_repo

        def _slow_get(rid):
            _time.sleep(1.0)  # exceeds the tiny load budget below
            return {"rule_id": rid}

        original_get = rules_repo.get
        rules_repo.get = _slow_get
        provider = _RecordingProvider(resolved=[], forbid_actions=True)
        try:
            outcome = execute_rule(
                "r-slow", provider=provider, load_timeout_seconds=0.05
            )
        finally:
            rules_repo.get = original_get

        # Load exceeded the budget -> failed outcome recorded (Req 3.1).
        assert outcome.disposition == "failed"
        events = history_repo.list_events()
        assert len(events) == 1
        assert events[0]["instances"][0]["result"] == "failed"

    dynamo.reset_clients()


def test_failed_rule_load_records_failed_outcome() -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_history_table()
        _create_config_table()

        import repositories.rules_repo as rules_repo

        def _boom_get(rid):
            raise RuntimeError("dynamo unavailable")

        original_get = rules_repo.get
        rules_repo.get = _boom_get
        try:
            outcome = execute_rule("r-err")
        finally:
            rules_repo.get = original_get

        assert outcome.disposition == "failed"
        events = history_repo.list_events()
        assert len(events) == 1
        assert events[0]["instances"][0]["result"] == "failed"

    dynamo.reset_clients()
