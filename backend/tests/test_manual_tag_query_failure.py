"""Integration test for tag-query failure during a manual action (Task 4.9).

**Validates: Requirements 5.4**

When the EC2 tag query (``describe_instances``) fails, the manual action records
a *failed* outcome in the History_Table with the error detail and the
``POST /api/actions`` route returns an error response. The EC2 client is a double
whose paginator raises a ``ClientError`` (modelling a describe failure); the real
:class:`EC2Provider` turns this into a ``TagQueryError``, and the history table is
moto-backed so the recorded failed outcome is inspected directly.
"""

from __future__ import annotations

import json

import boto3
from botocore.exceptions import ClientError
from moto import mock_aws

import router
from domain.actions import ManualActionRequest
from repositories import dynamo, history_repo
from services.actions_service import execute_manual_action
from services.ec2_service import EC2Provider
from services.resource_provider import TagQueryError
from tests.auth_helpers import authorized_event, create_auth_secret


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


class _DescribeFailsEC2:
    """EC2 client double whose describe_instances paginator raises."""

    def get_paginator(self, operation_name):
        raise ClientError(
            {"Error": {"Code": "UnauthorizedOperation", "Message": "denied"}},
            operation_name,
        )


def test_tag_query_failure_records_failed_outcome_and_errors() -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_history_table()

        provider = EC2Provider(client=_DescribeFailsEC2())
        request = ManualActionRequest(action="stop", tag_selector={"env": "dev"})

        # Service layer: the failure surfaces as TagQueryError...
        try:
            execute_manual_action(request, actor="operator", provider=provider)
            raised = False
        except TagQueryError:
            raised = True
        assert raised

        # ...and a failed outcome was recorded with error detail (Req 5.4).
        events = history_repo.list_events()
        assert len(events) == 1
        instances = events[0]["instances"]
        assert len(instances) == 1
        assert instances[0]["result"] == "failed"
        assert instances[0].get("error")

    dynamo.reset_clients()


def test_tag_query_failure_route_returns_error_response(monkeypatch) -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_history_table()
        create_auth_secret()

        # Force the default provider path used by the route to fail its query.
        provider = EC2Provider(client=_DescribeFailsEC2())
        import services.actions_service as actions_service

        monkeypatch.setattr(
            actions_service, "default_provider", lambda: provider
        )

        event = authorized_event(
            "POST",
            "/api/actions",
            body={"action": "stop", "tag_selector": {"env": "dev"}},
        )
        response = router.route_http(event)

        assert response["statusCode"] == 502
        assert json.loads(response["body"])["error"] == "tag_query_failed"

        # The failed outcome was still recorded (Req 5.4).
        assert len(history_repo.list_events()) == 1

    dynamo.reset_clients()
