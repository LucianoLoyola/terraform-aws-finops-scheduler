# Feature: aws-finops-scheduler, Property 15: Per-instance outcomes are recorded and summarized
"""Property test for per-instance outcome recording and summary (Task 4.7).

**Property 15: Per-instance outcomes are recorded and summarized**
**Validates: Requirements 3.7, 4.3**

For any matched instance set, a manual action records exactly one per-instance
outcome in the History_Table and the manual HTTP response summarizes exactly
those instances (one entry per affected instance, no more, no fewer). Instances
are created in a moto-backed EC2 with a shared tag so the selector matches all
of them; history is a moto-backed DynamoDB table. The action is driven through
the real ``POST /api/actions`` route so both the recorded event and the response
summary are asserted.
"""

from __future__ import annotations

import json

import boto3
from hypothesis import given, settings
from hypothesis import strategies as st
from moto import mock_aws

import router
from repositories import dynamo, history_repo
from services import ec2_service
from tests.auth_helpers import authorized_event, create_auth_secret

_AMI = "ami-12c6146b"
_action = st.sampled_from(["start", "stop"])
_count = st.integers(min_value=1, max_value=6)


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


@settings(max_examples=100, deadline=None)
@given(action=_action, count=_count)
def test_per_instance_outcomes_recorded_and_summarized(action: str, count: int) -> None:
    with mock_aws():
        dynamo.reset_clients()
        ec2_service.reset_client()
        _create_history_table()
        create_auth_secret()

        ec2 = boto3.client("ec2", region_name="us-east-1")
        run = ec2.run_instances(ImageId=_AMI, MinCount=count, MaxCount=count)
        instance_ids = {i["InstanceId"] for i in run["Instances"]}
        ec2.create_tags(
            Resources=list(instance_ids),
            Tags=[{"Key": "env", "Value": "dev"}],
        )

        event = authorized_event(
            "POST",
            "/api/actions",
            body={"action": action, "tag_selector": {"env": "dev"}},
        )
        response = router.route_http(event)

        assert response["statusCode"] == 200
        payload = json.loads(response["body"])
        assert payload["status"] == "ok"

        # The response summarizes exactly the matched instances (Req 4.3).
        summarized = {row["instance_id"] for row in payload["affected"]}
        assert summarized == instance_ids
        assert len(payload["affected"]) == count

        expected_result = "started" if action == "start" else "stopped"
        assert all(row["result"] == expected_result for row in payload["affected"])

        # History records exactly one outcome per affected instance (Req 3.7).
        events = history_repo.list_events()
        assert len(events) == 1
        recorded = events[0]["instances"]
        assert {r["instance_id"] for r in recorded} == instance_ids
        assert len(recorded) == count

    dynamo.reset_clients()
    ec2_service.reset_client()
