"""Task 6.13 — unit tests for the auth allowlist and unauthenticated password change.

Covers two concrete behaviours of the auth-middleware seam:

- ``POST /api/password`` requires a valid authenticated context: an
  unauthenticated request (no token) is rejected with 401 and the password is
  not changed (Req 8.3).
- The public allowlist: ``GET /api/health`` and ``POST /api/login`` are served
  without any token, while another protected route with no token is rejected
  (Req 7.5).
"""

from __future__ import annotations

import json

import boto3
from moto import mock_aws

from passlib.context import CryptContext

import router
from auth import secrets
from repositories import dynamo
from tests.auth_helpers import create_auth_secret


def _fast_bcrypt_context():
    return CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__rounds=4)


def test_unauthenticated_password_change_is_rejected() -> None:
    """POST /api/password with no token → 401 and the secret is unchanged (Req 8.3)."""
    original = secrets._pwd_context
    secrets._pwd_context = _fast_bcrypt_context()
    try:
        with mock_aws():
            dynamo.reset_clients()
            stored_before = create_auth_secret(must_reset=True)

            event = {
                "httpMethod": "POST",
                "path": "/api/password",
                # No Authorization header at all.
                "headers": {},
                "body": json.dumps({"new_password": "MyN3wStrongPass"}),
            }
            response = router.route_http(event)
            body = json.loads(response["body"])

            assert response["statusCode"] == 401
            assert body["error"] == "unauthorized"

            # The secret was not touched: same hash, must_reset still true.
            secrets.reset_client()
            after = secrets.get_secret()
            assert after["password_hash"] == stored_before["password_hash"]
            assert after["must_reset"] is True
    finally:
        secrets._pwd_context = original
        dynamo.reset_clients()
        secrets.reset_client()


def test_health_is_public() -> None:
    """GET /api/health is served without any token (Req 7.5)."""
    with mock_aws():
        event = {"httpMethod": "GET", "path": "/api/health", "headers": {}}
        response = router.route_http(event)
        assert response["statusCode"] == 200
        assert json.loads(response["body"]) == {"status": "ok"}


def test_login_is_public() -> None:
    """POST /api/login does not require a token to reach the handler (Req 7.5).

    With no matching credentials it returns the indistinguishable
    ``invalid_credentials`` body — the point is the auth middleware let the
    request through rather than rejecting it as unauthorized.
    """
    original = secrets._pwd_context
    secrets._pwd_context = _fast_bcrypt_context()
    try:
        with mock_aws():
            dynamo.reset_clients()
            # config table for the login rate-limit counter.
            boto3.client("dynamodb", region_name="us-east-1").create_table(
                TableName="config",
                AttributeDefinitions=[{"AttributeName": "key", "AttributeType": "S"}],
                KeySchema=[{"AttributeName": "key", "KeyType": "HASH"}],
                BillingMode="PAY_PER_REQUEST",
            )
            create_auth_secret()

            event = {
                "httpMethod": "POST",
                "path": "/api/login",
                "headers": {},
                "body": json.dumps({"username": "nobody", "password": "wrong"}),
            }
            response = router.route_http(event)
            body = json.loads(response["body"])

            # Reached the login handler (not a middleware 401): invalid creds.
            assert response["statusCode"] == 401
            assert body == {"error": "invalid_credentials"}
    finally:
        secrets._pwd_context = original
        dynamo.reset_clients()
        secrets.reset_client()


def test_protected_route_without_token_is_rejected() -> None:
    """A protected route with no token is rejected as unauthorized (Req 7.5)."""
    with mock_aws():
        create_auth_secret()
        event = {
            "httpMethod": "POST",
            "path": "/api/actions",
            "headers": {},
            "body": json.dumps({}),
        }
        response = router.route_http(event)
        assert response["statusCode"] == 401
        assert json.loads(response["body"])["error"] == "unauthorized"
    secrets.reset_client()
