"""Task 11.1 — unit tests for the UI list endpoints.

- ``GET /api/instances`` lists EC2 instances via the provider (Req 6.4 UI feed).
- ``GET /api/history`` returns history most-recent-first / empty when none (Req 6.4, 6.7).

Both routes require auth; requests carry a valid bearer token and the middleware
reads a moto-backed Auth_Secret.
"""

from __future__ import annotations

import json

import boto3
from moto import mock_aws

import router
from repositories import dynamo, history_repo
from services import ec2_service
from tests.auth_helpers import authorized_event, create_auth_secret

REGION = "us-east-1"
_AMI = "ami-12c6146b"


def _create_history_table() -> None:
    boto3.client("dynamodb", region_name=REGION).create_table(
        TableName="history",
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


def test_list_instances_returns_tagged_instances() -> None:
    with mock_aws():
        dynamo.reset_clients()
        ec2_service.reset_client()
        create_auth_secret()

        ec2 = boto3.client("ec2", region_name=REGION)
        run = ec2.run_instances(ImageId=_AMI, MinCount=2, MaxCount=2)
        ids = [i["InstanceId"] for i in run["Instances"]]
        ec2.create_tags(
            Resources=ids, Tags=[{"Key": "env", "Value": "dev"}, {"Key": "Name", "Value": "web"}]
        )

        resp = router.route_http(authorized_event("GET", "/api/instances"))
        assert resp["statusCode"] == 200
        body = json.loads(resp["body"])
        assert len(body["instances"]) == 2
        first = body["instances"][0]
        assert first["tags"]["env"] == "dev"
        assert first["name"] == "web"
        assert "state" in first

    dynamo.reset_clients()
    ec2_service.reset_client()


def test_list_history_empty_returns_empty_events() -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_history_table()
        create_auth_secret()

        resp = router.route_http(authorized_event("GET", "/api/history"))
        assert resp["statusCode"] == 200
        assert json.loads(resp["body"]) == {"events": []}

    dynamo.reset_clients()
