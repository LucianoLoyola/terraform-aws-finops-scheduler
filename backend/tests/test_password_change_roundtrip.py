# Feature: aws-finops-scheduler, Property 27: Password change round-trip clears the reset flag
"""Task 6.11 — property test for the password-change round-trip.

**Property 27: Password change round-trip clears the reset flag**
**Validates: Requirements 8.4, 8.5**

For any new password satisfying the rules, a password change SHALL rewrite the
Auth_Secret with a hash that verifies against that password and SHALL set the
``must_reset`` flag to false.

The change is driven end-to-end through :func:`router.route_http` with a valid
bearer token; afterwards the secret is read back from the moto
``secretsmanager`` backend to confirm the rewritten hash and cleared flag.
"""

from __future__ import annotations

import json

from hypothesis import given, settings
from hypothesis import strategies as st
from moto import mock_aws

import pytest
from passlib.context import CryptContext

import router
from auth import secrets
from repositories import dynamo
from tests.auth_helpers import authorized_event, create_auth_secret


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


# New passwords satisfying the rules: >=12 chars with at least one letter and
# at least one digit.
_valid_passwords = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=12,
    max_size=40,
).filter(lambda s: any(c.isalpha() for c in s) and any(c.isdigit() for c in s))


@settings(max_examples=100, deadline=None)
@given(new_password=_valid_passwords)
def test_password_change_rewrites_hash_and_clears_reset(new_password: str) -> None:
    with mock_aws():
        dynamo.reset_clients()
        # Start with must_reset=True so we also confirm the round-trip clears it.
        create_auth_secret(must_reset=True)

        event = authorized_event(
            "POST", "/api/password", body={"new_password": new_password}
        )
        response = router.route_http(event)
        body = json.loads(response["body"])

        assert response["statusCode"] == 200
        assert body == {"status": "password_changed"}

        # Read the rewritten secret back and assert the invariants (Req 8.4, 8.5).
        secrets.reset_client()
        stored = secrets.get_secret()
        assert stored["must_reset"] is False
        assert secrets.verify_password(new_password, stored["password_hash"])

    dynamo.reset_clients()
    secrets.reset_client()
