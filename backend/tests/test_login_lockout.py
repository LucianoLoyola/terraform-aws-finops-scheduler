# Feature: aws-finops-scheduler, Property 25: Lockout after five failures within the window
"""Task 6.8 — property test for lockout after five failures within the window.

**Property 25: Lockout after five failures within the window**
**Validates: Requirements 7.9**

For any username, after 5 consecutive failed login attempts within a 15-minute
window, further attempts SHALL be rejected with a rate-limit response (429
``too_many_attempts``) for the lockout period. The Auth_Secret lives in a moto
``secretsmanager`` backend and the per-username counter in a moto ``config``
DynamoDB table so login runs end-to-end through the router.
"""

from __future__ import annotations

import json

import boto3
from hypothesis import given, settings
from hypothesis import strategies as st
from moto import mock_aws

import pytest
from passlib.context import CryptContext

import router
from auth import secrets
from repositories import dynamo

REGION = "us-east-1"
KNOWN_USERNAME = "ops"
KNOWN_PASSWORD = "Sup3rSecretPass"
SIGNING_KEY = "signing-key-abcdefghijklmnopqrstuvwxyz012345"


@pytest.fixture(autouse=True)
def _fast_bcrypt():
    # Real bcrypt at the minimum cost factor so 100-example properties run fast.
    original = secrets._pwd_context
    secrets._pwd_context = CryptContext(
        schemes=["bcrypt"], deprecated="auto", bcrypt__rounds=4
    )
    try:
        yield
    finally:
        secrets._pwd_context = original


# Wrong passwords never equal the known-good one, so every attempt is a failure.
_wrong_passwords = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=1,
    max_size=32,
).filter(lambda p: p != KNOWN_PASSWORD)


def _create_config_table(name: str = "config") -> None:
    boto3.client("dynamodb", region_name=REGION).create_table(
        TableName=name,
        AttributeDefinitions=[{"AttributeName": "key", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "key", "KeyType": "HASH"}],
        BillingMode="PAY_PER_REQUEST",
    )


def _create_auth_secret() -> None:
    secrets.reset_client()
    payload = {
        "username": KNOWN_USERNAME,
        "password_hash": secrets.hash_password(KNOWN_PASSWORD),
        "jwt_signing_key": SIGNING_KEY,
        "must_reset": False,
    }
    boto3.client("secretsmanager", region_name=REGION).create_secret(
        Name="Auth_Secret", SecretString=json.dumps(payload)
    )


def _login(username: str, password: str) -> dict:
    event = {
        "httpMethod": "POST",
        "path": "/api/login",
        "body": json.dumps({"username": username, "password": password}),
    }
    return router.route_http(event)


@settings(max_examples=100, deadline=None)
@given(
    bad_passwords=st.lists(_wrong_passwords, min_size=5, max_size=8),
)
def test_lockout_after_five_failures_within_window(bad_passwords: list[str]) -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_config_table()
        _create_auth_secret()

        # First four failures are ordinary invalid_credentials (401).
        for password in bad_passwords[:4]:
            response = _login(KNOWN_USERNAME, password)
            assert response["statusCode"] == 401
            assert json.loads(response["body"]) == {"error": "invalid_credentials"}

        # The fifth failure trips the counter to the threshold; the *next*
        # attempt (6th) is refused with the rate-limit response (Req 7.9).
        fifth = _login(KNOWN_USERNAME, bad_passwords[4])
        assert fifth["statusCode"] == 401

        # Any further attempt within the window is locked out with 429, even a
        # correct password, and it never yields a token.
        locked = _login(KNOWN_USERNAME, KNOWN_PASSWORD)
        assert locked["statusCode"] == 429
        locked_body = json.loads(locked["body"])
        assert locked_body["error"] == "too_many_attempts"
        assert locked_body["retry_after"] == router.LOGIN_WINDOW_SECONDS
        assert "token" not in locked_body

    dynamo.reset_clients()
    secrets.reset_client()


@settings(max_examples=100, deadline=None)
@given(bad_passwords=st.lists(_wrong_passwords, min_size=0, max_size=4))
def test_fewer_than_five_failures_do_not_lock_out(bad_passwords: list[str]) -> None:
    # Below the threshold, a subsequent correct login still succeeds and the
    # failure counter is reset (Req 7.9).
    with mock_aws():
        dynamo.reset_clients()
        _create_config_table()
        _create_auth_secret()

        for password in bad_passwords:
            assert _login(KNOWN_USERNAME, password)["statusCode"] == 401

        success = _login(KNOWN_USERNAME, KNOWN_PASSWORD)
        assert success["statusCode"] == 200
        body = json.loads(success["body"])
        assert body["token"]
        assert body["expires_in"] > 0

    dynamo.reset_clients()
    secrets.reset_client()
