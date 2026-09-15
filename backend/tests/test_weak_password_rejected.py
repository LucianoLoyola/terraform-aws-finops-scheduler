# Feature: aws-finops-scheduler, Property 28: Weak passwords are rejected without change
"""Task 6.12 — property test for weak-password rejection.

**Property 28: Weak passwords are rejected without change**
**Validates: Requirements 8.6**

For any candidate password shorter than 12 characters, or lacking at least one
letter, or lacking at least one digit, the password change SHALL be rejected
with the unmet rule and the Auth_Secret SHALL be left unmodified.

The change is driven end-to-end through :func:`router.route_http` with a valid
bearer token; afterwards the secret is read back from the moto
``secretsmanager`` backend to confirm nothing changed.
"""

from __future__ import annotations

import json

from hypothesis import assume, given, settings
from hypothesis import strategies as st
from moto import mock_aws

import pytest
from passlib.context import CryptContext

import router
from auth import secrets
from repositories import dynamo
from tests.auth_helpers import authorized_event, create_auth_secret

_PRINTABLE = st.characters(min_codepoint=33, max_codepoint=126)


def _is_weak(password: str) -> bool:
    """Mirror the router policy: weak iff <12 chars, no letter, or no digit."""
    return (
        len(password) < 12
        or not any(c.isalpha() for c in password)
        or not any(c.isdigit() for c in password)
    )


# Weak passwords: too short, letters-only (no digit), or digits-only (no
# letter). Combined so the property exercises each unmet rule.
_too_short = st.text(alphabet=_PRINTABLE, min_size=0, max_size=11)
_no_digit = st.text(
    alphabet=st.characters(whitelist_categories=("Lu", "Ll")),
    min_size=12,
    max_size=30,
)
_no_letter = st.text(alphabet=st.characters(whitelist_categories=("Nd",)), min_size=12, max_size=30)

_weak_passwords = st.one_of(_too_short, _no_digit, _no_letter).filter(_is_weak)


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


@settings(max_examples=100, deadline=None)
@given(weak_password=_weak_passwords)
def test_weak_password_is_rejected_without_modifying_secret(
    weak_password: str,
) -> None:
    assume(_is_weak(weak_password))
    with mock_aws():
        dynamo.reset_clients()
        original = create_auth_secret(must_reset=True)

        event = authorized_event(
            "POST", "/api/password", body={"new_password": weak_password}
        )
        response = router.route_http(event)
        body = json.loads(response["body"])

        # Rejected describing the unmet rule (Req 8.6).
        assert response["statusCode"] == 400
        assert body["error"] == "weak_password"
        assert "detail" in body

        # Secret left unmodified: same hash and must_reset still true (Req 8.6).
        secrets.reset_client()
        stored = secrets.get_secret()
        assert stored["password_hash"] == original["password_hash"]
        assert stored["must_reset"] is True

    dynamo.reset_clients()
    secrets.reset_client()
