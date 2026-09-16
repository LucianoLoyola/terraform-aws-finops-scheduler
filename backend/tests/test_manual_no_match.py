# Feature: aws-finops-scheduler, Property 13: No-match records a none-affected outcome
"""Property test for the manual no-match outcome (Task 4.6).

**Property 13: No-match records a none-affected outcome**
**Validates: Requirements 3.4, 4.4, 5.3**

For any tag selector that matches no instances, a manual action neither starts
nor stops anything and records a *none-affected* outcome in the History_Table,
while the manual response reports success (``no_instances_matched``). The
provider is a recording double whose ``resolve`` always returns no instances;
history is a moto-backed DynamoDB table so the recorded event is inspected
directly.
"""

from __future__ import annotations

import boto3
from hypothesis import given, settings
from hypothesis import strategies as st
from moto import mock_aws

from domain.actions import ManualActionRequest
from repositories import dynamo, history_repo
from services.actions_service import execute_manual_action

_tag_key = st.sampled_from(["env", "team", "tier", "app"])
_tag_value = st.sampled_from(["dev", "prod", "web", "db"])
_selector = st.dictionaries(_tag_key, _tag_value, min_size=1, max_size=3)
_action = st.sampled_from(["start", "stop"])


def _create_history_table(name: str = "history") -> None:
    boto3.client("dynamodb", region_name="us-east-1").create_table(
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


class _NoMatchProvider:
    """Provider whose resolve matches nothing; start/stop must never be called."""

    resource_type = "ec2"

    def __init__(self) -> None:
        self.start_calls: list[list[str]] = []
        self.stop_calls: list[list[str]] = []

    def resolve(self, tag_selector):
        return []

    def start(self, resource_ids):
        self.start_calls.append(list(resource_ids))
        raise AssertionError("start must not be invoked on a no-match")

    def stop(self, resource_ids):
        self.stop_calls.append(list(resource_ids))
        raise AssertionError("stop must not be invoked on a no-match")


@settings(max_examples=100, deadline=None)
@given(selector=_selector, action=_action)
def test_no_match_records_none_affected(selector, action: str) -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_history_table()

        provider = _NoMatchProvider()
        request = ManualActionRequest(action=action, tag_selector=dict(selector))

        outcome = execute_manual_action(request, actor="operator", provider=provider)

        # Neither start nor stop was invoked (Req 3.4/4.4).
        assert provider.start_calls == []
        assert provider.stop_calls == []

        # Manual response reports the no-match success disposition (Req 4.4).
        assert outcome.disposition == "no_instances_matched"
        assert outcome.results == []

        # Exactly one history event, recording a none-affected outcome (Req 5.3).
        events = history_repo.list_events()
        assert len(events) == 1
        event = events[0]
        assert event["trigger"] == "manual"
        assert event["action"] == action
        instances = event["instances"]
        assert len(instances) == 1
        assert instances[0]["result"] == "none"

    dynamo.reset_clients()
