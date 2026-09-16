# Feature: aws-finops-scheduler, Property 5: Rule CRUD round-trip and not-found
"""Task 8.12 — property test for rule CRUD round-trip and not-found.

**Property 5: Rule CRUD round-trip and not-found**
**Validates: Requirements 1.1, 1.6, 1.7, 1.12**

For any valid rule driven end-to-end through the REST router
(:func:`router.route_http`) against moto-backed DynamoDB (``rules`` table) and a
moto-backed EventBridge Scheduler:

- **create** (Req 1.1) persists the rule and returns a ``rule_id`` +
  ``scheduler_name``; the rule is then **readable** by that id.
- **edit** (Req 1.6) updates the stored rule (a changed field is reflected on a
  subsequent read).
- **delete** (Req 1.7) removes the rule (a subsequent read returns 404).
- **not-found** (Req 1.12): editing or deleting an id that does not exist is
  rejected with 404 ``rule_not_found`` and modifies nothing.

Auth is real: the request carries a valid bearer token and the middleware reads
a moto-backed Auth_Secret (via ``tests/auth_helpers``). The scheduler env vars
are configured exactly as in the Task 8.7/8.8 tests so provisioning succeeds.
"""

from __future__ import annotations

import json
import os
import uuid

import boto3
from hypothesis import given, settings
from hypothesis import strategies as st
from moto import mock_aws

import router
from repositories import dynamo
from services import scheduler_service
from tests.auth_helpers import authorized_event, create_auth_secret

REGION = "us-east-1"
_TARGET_LAMBDA = "arn:aws:lambda:us-east-1:123456789012:function:finops"
_ROLE_ARN = "arn:aws:iam::123456789012:role/finops-scheduler"

_WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
_TIMEZONES = st.sampled_from(
    ["UTC", "America/New_York", "Europe/Madrid", "Asia/Tokyo", "America/Sao_Paulo"]
)
_hour = st.integers(min_value=0, max_value=23)
_minute = st.integers(min_value=0, max_value=59)


@st.composite
def _valid_rule_body(draw) -> dict:
    """Draw a valid ``POST /api/rules`` body spanning all four presets."""
    preset = draw(
        st.sampled_from(["everyday", "weekdays", "days_of_week", "days_of_month"])
    )
    days: list = []
    if preset == "days_of_week":
        days = draw(
            st.lists(st.sampled_from(_WEEKDAYS), min_size=1, max_size=7, unique=True)
        )
    elif preset == "days_of_month":
        days = draw(
            st.lists(
                st.integers(min_value=1, max_value=31),
                min_size=1,
                max_size=10,
                unique=True,
            )
        )
    hour = draw(_hour)
    minute = draw(_minute)
    return {
        "name": draw(st.text(min_size=1, max_size=20).filter(lambda s: s.strip())),
        "action": draw(st.sampled_from(["start", "stop"])),
        "tag_selector": {"env": "dev"},
        "schedule_type": "preset",
        "preset": preset,
        "days": days,
        "time": f"{hour:02d}:{minute:02d}",
        "timezone": draw(_TIMEZONES),
        "exceptions": [],
        "enabled": True,
    }


def _create_rules_table() -> None:
    boto3.client("dynamodb", region_name=REGION).create_table(
        TableName="rules",
        AttributeDefinitions=[{"AttributeName": "rule_id", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "rule_id", "KeyType": "HASH"}],
        BillingMode="PAY_PER_REQUEST",
    )


def _create_config_table() -> None:
    boto3.client("dynamodb", region_name=REGION).create_table(
        TableName="config",
        AttributeDefinitions=[{"AttributeName": "key", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "key", "KeyType": "HASH"}],
        BillingMode="PAY_PER_REQUEST",
    )


def _install_scheduler_env() -> None:
    os.environ["SCHEDULER_TARGET_LAMBDA_ARN"] = _TARGET_LAMBDA
    os.environ["SCHEDULER_ROLE_ARN"] = _ROLE_ARN
    os.environ.pop("SCHEDULER_GROUP_NAME", None)
    scheduler_service.reset_client()


def _body(resp: dict) -> dict:
    return json.loads(resp["body"])


@settings(max_examples=100, deadline=None)
@given(create_body=_valid_rule_body(), edited_body=_valid_rule_body())
def test_rule_crud_round_trip_and_not_found(create_body: dict, edited_body: dict) -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_rules_table()
        _create_config_table()
        create_auth_secret()
        _install_scheduler_env()

        # --- create (Req 1.1) -----------------------------------------------
        resp = router.route_http(
            authorized_event("POST", "/api/rules", body=create_body)
        )
        assert resp["statusCode"] == 201
        created = _body(resp)
        rule_id = created["rule_id"]
        assert rule_id
        assert created["scheduler_name"] == f"finops-{rule_id}"

        # readable by id
        resp = router.route_http(authorized_event("GET", f"/api/rules/{rule_id}"))
        assert resp["statusCode"] == 200
        stored = _body(resp)["rule"]
        assert stored["rule_id"] == rule_id
        assert stored["action"] == create_body["action"]

        # appears in the collection listing
        resp = router.route_http(authorized_event("GET", "/api/rules"))
        assert resp["statusCode"] == 200
        assert rule_id in {r["rule_id"] for r in _body(resp)["rules"]}

        # --- edit (Req 1.6) -------------------------------------------------
        resp = router.route_http(
            authorized_event("PUT", f"/api/rules/{rule_id}", body=edited_body)
        )
        assert resp["statusCode"] == 200

        resp = router.route_http(authorized_event("GET", f"/api/rules/{rule_id}"))
        assert resp["statusCode"] == 200
        edited = _body(resp)["rule"]
        assert edited["action"] == edited_body["action"]
        assert edited["time"] == edited_body["time"]
        assert edited["timezone"] == edited_body["timezone"]

        # --- delete (Req 1.7) -----------------------------------------------
        resp = router.route_http(authorized_event("DELETE", f"/api/rules/{rule_id}"))
        assert resp["statusCode"] == 200

        resp = router.route_http(authorized_event("GET", f"/api/rules/{rule_id}"))
        assert resp["statusCode"] == 404
        assert _body(resp)["error"] == "rule_not_found"

        # --- not-found on edit/delete of an absent id (Req 1.12) ------------
        missing_id = str(uuid.uuid4())

        resp = router.route_http(
            authorized_event("PUT", f"/api/rules/{missing_id}", body=edited_body)
        )
        assert resp["statusCode"] == 404
        assert _body(resp)["error"] == "rule_not_found"

        resp = router.route_http(authorized_event("DELETE", f"/api/rules/{missing_id}"))
        assert resp["statusCode"] == 404
        assert _body(resp)["error"] == "rule_not_found"

    dynamo.reset_clients()
    scheduler_service.reset_client()
