# Feature: aws-finops-scheduler, Property 24: Login refused while reset is required
"""Task 6.7 — property test for login refusal while reset is required.

**Property 24: Login refused while reset is required**
**Validates: Requirements 7.7**

For any valid credentials presented while the Auth_Secret ``must_reset`` flag is
true, ``POST /api/login`` SHALL be refused with a password-reset-required
response (403) and SHALL NOT issue a token. The Auth_Secret lives in a moto
``secretsmanager`` backend and the login counter in a moto ``config`` DynamoDB
table so login runs end-to-end through the router.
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


# Valid credential pairs: any non-empty username/password we then store as the
# known-good credentials, so the pair is always "valid" for that run.
_usernames = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=1,
    max_size=32,
)
_passwords = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=1,
    max_size=32,
)
_signing_keys = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=32,
    max_size=64,
)


def _create_config_table(name: str = "config") -> None:
    boto3.client("dynamodb", region_name=REGION).create_table(
        TableName=name,
        AttributeDefinitions=[{"AttributeName": "key", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "key", "KeyType": "HASH"}],
        BillingMode="PAY_PER_REQUEST",
    )


def _create_auth_secret(username: str, password: str, signing_key: str) -> None:
    secrets.reset_client()
    payload = {
        "username": username,
        "password_hash": secrets.hash_password(password),
        "jwt_signing_key": signing_key,
        "must_reset": True,
    }
    boto3.client("secretsmanager", region_name=REGION).create_secret(
        Name="Auth_Secret", SecretString=json.dumps(payload)
    )


@settings(max_examples=100, deadline=None)
@given(username=_usernames, password=_passwords, signing_key=_signing_keys)
def test_valid_login_while_must_reset_is_refused_without_token(
    username: str, password: str, signing_key: str
) -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_config_table()
        _create_auth_secret(username, password, signing_key)

        event = {
            "httpMethod": "POST",
            "path": "/api/login",
            "body": json.dumps({"username": username, "password": password}),
        }
        response = router.route_http(event)
        body = json.loads(response["body"])

        # Valid credentials + must_reset => refused with 403 and no token (Req 7.7).
        assert response["statusCode"] == 403
        assert body == {"error": "password_reset_required"}
        assert "token" not in body

    dynamo.reset_clients()
    secrets.reset_client()
