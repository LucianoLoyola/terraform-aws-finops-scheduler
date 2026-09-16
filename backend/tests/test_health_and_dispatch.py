"""Task 1.1 — unit tests for the health route and invocation dispatch/routing.

Covers:
- ``GET /api/health`` returns 200 without auth (Req 10.2, 7.5).
- A ``{"source":"scheduler","rule_id":...}`` event is routed to the
  scheduled-execution seam and an HTTP event to the REST seam (Req 10.1, 10.5).

These are example-based unit tests; the exhaustive dispatch/routing property
tests (Properties 29-31) come in Task 9.
"""

from __future__ import annotations

import json

import handler
import router


# --- GET /api/health returns 200 without auth (Req 10.2, 7.5) ---------------


def test_health_route_returns_200_without_auth():
    event = {"httpMethod": "GET", "path": "/api/health"}
    response = router.route_http(event)

    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == {"status": "ok"}


def test_health_is_reachable_through_the_handler_without_auth():
    event = {"httpMethod": "GET", "path": "/api/health"}
    response = handler.handler(event)

    assert response["statusCode"] == 200
    assert json.loads(response["body"])["status"] == "ok"


def test_health_route_is_on_the_public_allowlist():
    # The auth middleware seam must not block the health route.
    assert router.auth_middleware(
        {"httpMethod": "GET", "path": "/api/health"}, "GET", "/api/health"
    ) is None


# --- Dispatch classification (Req 10.1) -------------------------------------


def test_classify_http_event_by_http_method():
    assert (
        handler.classify_invocation({"httpMethod": "GET", "path": "/api/health"})
        == handler.INVOCATION_HTTP
    )


def test_classify_http_event_by_request_context():
    assert (
        handler.classify_invocation({"requestContext": {"stage": "prod"}})
        == handler.INVOCATION_HTTP
    )


def test_classify_scheduler_event():
    event = {"source": "scheduler", "rule_id": "9f1c-abc"}
    assert handler.classify_invocation(event) == handler.INVOCATION_SCHEDULER


def test_classify_unknown_event():
    assert handler.classify_invocation({"foo": "bar"}) == handler.INVOCATION_UNKNOWN
    assert handler.classify_invocation(None) == handler.INVOCATION_UNKNOWN
    assert handler.classify_invocation([]) == handler.INVOCATION_UNKNOWN


# --- Scheduler event routes to the scheduled-execution seam (Req 10.5) ------


def test_scheduler_event_routes_to_scheduled_execution_seam():
    # The scheduler seam now delegates to the real executor (execute_rule),
    # which records to the History_Table. Back it with moto and reference a
    # rule that does not exist, so the executor cleanly skips (Req 3.9) — the
    # point of this test is that the scheduler event is *routed* to the executor.
    import boto3
    from moto import mock_aws

    from repositories import dynamo, history_repo

    with mock_aws():
        dynamo.reset_clients()
        boto3.client("dynamodb", region_name="us-east-1").create_table(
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
        boto3.client("dynamodb", region_name="us-east-1").create_table(
            TableName="config",
            AttributeDefinitions=[{"AttributeName": "key", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "key", "KeyType": "HASH"}],
            BillingMode="PAY_PER_REQUEST",
        )
        # The rules table exists but is empty, so the referenced rule is absent
        # (a clean "skipped"), rather than the table itself being missing.
        boto3.client("dynamodb", region_name="us-east-1").create_table(
            TableName="rules",
            AttributeDefinitions=[{"AttributeName": "rule_id", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "rule_id", "KeyType": "HASH"}],
            BillingMode="PAY_PER_REQUEST",
        )

        event = {"source": "scheduler", "rule_id": "rule-123"}
        response = handler.handler(event)

        assert response["outcome"] == "scheduled"
        assert response["routed"] is True
        assert response["rule_id"] == "rule-123"
        # The executor ran (missing rule -> skipped) and recorded an event.
        assert response["disposition"] == "skipped"

    dynamo.reset_clients()


# --- HTTP event routes to the REST seam (Req 10.2) --------------------------


def test_http_event_routes_to_rest_seam():
    event = {"httpMethod": "GET", "path": "/api/health"}
    response = handler.handler(event)

    # Reaching the REST handler yields an API-Gateway-shaped response.
    assert response["statusCode"] == 200
    assert response["headers"]["Content-Type"] == "application/json"


def test_unknown_http_api_route_returns_404_when_authenticated():
    # Auth runs before routing, so an unknown *protected* route is reached only
    # with a valid token; then it resolves to 404 rather than a scheduler route.
    from moto import mock_aws

    from tests.auth_helpers import authorized_event, create_auth_secret

    with mock_aws():
        create_auth_secret()
        event = authorized_event("GET", "/api/does-not-exist")
        response = handler.handler(event)

    assert response["statusCode"] == 404
    assert json.loads(response["body"]) == {"error": "not_found"}


def test_unknown_http_api_route_without_token_is_rejected_by_auth():
    # Without a token the middleware short-circuits before routing (Req 7.5/7.6).
    event = {"httpMethod": "GET", "path": "/api/does-not-exist"}
    response = handler.handler(event)

    assert response["statusCode"] == 401


# --- Unknown invocation rejected with an error outcome (Req 10.6) -----------


def test_unknown_invocation_is_rejected_without_routing():
    response = handler.handler({"foo": "bar"})

    assert response["outcome"] == "error"
    assert response["routed"] is False


# --- Non-/api HTTP path hits the SPA seam (Req 10.3/10.4 wiring) ------------


def test_non_api_path_routes_to_spa_seam():
    event = {"httpMethod": "GET", "path": "/rules"}
    response = router.route_http(event)

    assert response["statusCode"] == 200
    assert response["headers"]["Content-Type"].startswith("text/html")
