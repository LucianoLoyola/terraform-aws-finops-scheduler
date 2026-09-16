# Feature: aws-finops-scheduler, Property 23: Credential failure is indistinguishable and yields no token
"""Task 6.6 — property test for indistinguishable credential failure.

**Property 23: Credential failure is indistinguishable and yields no token**
**Validates: Requirements 7.4**

For any invalid-username case and any invalid-password case, ``POST /api/login``
SHALL return the identical ``invalid_credentials`` response body without
disclosing which field was wrong, and SHALL NOT issue a token. The Auth_Secret
lives in a moto ``secretsmanager`` backend and the per-username login counter in
a moto ``config`` DynamoDB table so login runs end-to-end through the router.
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
    # Exercise real bcrypt but at the minimum cost factor so 100-example
    # properties run quickly (see auth_helpers.fast_bcrypt for rationale).
    original = secrets._pwd_context
    secrets._pwd_context = CryptContext(
        schemes=["bcrypt"], deprecated="auto", bcrypt__rounds=4
    )
    try:
        yield
    finally:
        secrets._pwd_context = original


# Identifiers/passwords that never coincide with the known-good credentials.
_other_usernames = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=1,
    max_size=32,
).filter(lambda u: u != KNOWN_USERNAME)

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


def _create_auth_secret(must_reset: bool = False) -> None:
    secrets.reset_client()
    payload = {
        "username": KNOWN_USERNAME,
        "password_hash": secrets.hash_password(KNOWN_PASSWORD),
        "jwt_signing_key": SIGNING_KEY,
        "must_reset": must_reset,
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


# The canonical failure response body every invalid attempt must produce.
_EXPECTED_BODY = {"error": "invalid_credentials"}


@settings(max_examples=100, deadline=None)
@given(username=_other_usernames, password=st.one_of(_wrong_passwords, st.just(KNOWN_PASSWORD)))
def test_invalid_username_is_indistinguishable_and_tokenless(
    username: str, password: str
) -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_config_table()
        _create_auth_secret()

        response = _login(username, password)
        body = json.loads(response["body"])

        # Identical status + body, regardless of which field was wrong (Req 7.4).
        assert response["statusCode"] == 401
        assert body == _EXPECTED_BODY
        # No token is issued.
        assert "token" not in body

    dynamo.reset_clients()
    secrets.reset_client()


@settings(max_examples=100, deadline=None)
@given(password=_wrong_passwords)
def test_invalid_password_is_indistinguishable_and_tokenless(password: str) -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_config_table()
        _create_auth_secret()

        response = _login(KNOWN_USERNAME, password)
        body = json.loads(response["body"])

        assert response["statusCode"] == 401
        assert body == _EXPECTED_BODY
        assert "token" not in body

    dynamo.reset_clients()
    secrets.reset_client()


@settings(max_examples=100, deadline=None)
@given(
    bad_username=_other_usernames,
    bad_password=_wrong_passwords,
)
def test_invalid_username_and_invalid_password_produce_the_same_body(
    bad_username: str, bad_password: str
) -> None:
    # The two failure modes (unknown user vs wrong password) are byte-for-byte
    # identical, so an attacker cannot distinguish them (Req 7.4).
    with mock_aws():
        dynamo.reset_clients()
        _create_config_table()
        _create_auth_secret()

        wrong_user = _login(bad_username, KNOWN_PASSWORD)
        wrong_pass = _login(KNOWN_USERNAME, bad_password)

        assert wrong_user["statusCode"] == wrong_pass["statusCode"] == 401
        assert wrong_user["body"] == wrong_pass["body"]
        assert "token" not in json.loads(wrong_user["body"])
        assert "token" not in json.loads(wrong_pass["body"])

    dynamo.reset_clients()
    secrets.reset_client()
