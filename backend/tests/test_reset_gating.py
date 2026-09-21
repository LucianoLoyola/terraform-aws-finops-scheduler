# Feature: aws-finops-scheduler, Property 26: Reset gating allows only the password endpoint
"""Task 6.10 — property test for reset gating.

**Property 26: Reset gating allows only the password endpoint**
**Validates: Requirements 8.2**

For any protected endpoint other than ``POST /api/password``, while the
Auth_Secret ``must_reset`` flag is true the request SHALL be rejected with a
``password_change_required`` response; ``POST /api/password`` (with a valid
authenticated context) SHALL proceed.

The Auth_Secret lives in a moto ``secretsmanager`` backend and each request is
driven end-to-end through :func:`router.route_http` carrying a valid bearer
token minted by the shared auth helpers.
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
from auth.jwt import SCOPE_PASSWORD_RESET
from repositories import dynamo
from tests.auth_helpers import (
    DEFAULT_SIGNING_KEY,
    authorized_event,
    create_auth_secret,
)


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


# Protected endpoints other than POST /api/password, drawn from the router's
# own route table so the property tracks whatever routes exist. Public routes
# (health/login) are excluded because they are never gated.
_OTHER_PROTECTED_ROUTES = sorted(
    (method, path)
    for (method, path) in router.ROUTE_TABLE
    if (method, path) not in router.PUBLIC_ROUTES
    and (method, path) != router.PASSWORD_CHANGE_ROUTE
)


@settings(max_examples=100, deadline=None)
@given(route=st.sampled_from(_OTHER_PROTECTED_ROUTES))
def test_other_protected_routes_are_gated_while_must_reset(route) -> None:
    method, path = route
    with mock_aws():
        dynamo.reset_clients()
        create_auth_secret(must_reset=True)

        event = authorized_event(method, path, body={})
        response = router.route_http(event)
        body = json.loads(response["body"])

        # Gated with a password-change-required response (Req 8.2).
        assert response["statusCode"] == 403
        assert body == {"error": "password_change_required"}

    dynamo.reset_clients()
    secrets.reset_client()


@settings(max_examples=100, deadline=None)
@given(
    new_password=st.text(
        alphabet=st.characters(min_codepoint=33, max_codepoint=126),
        min_size=12,
        max_size=40,
    ).filter(
        lambda s: any(c.isalpha() for c in s) and any(c.isdigit() for c in s)
    )
)
def test_password_endpoint_proceeds_while_must_reset(new_password: str) -> None:
    with mock_aws():
        dynamo.reset_clients()
        create_auth_secret(must_reset=True)

        event = authorized_event(
            "POST",
            "/api/password",
            body={"new_password": new_password},
            signing_key=DEFAULT_SIGNING_KEY,
        )
        response = router.route_http(event)
        body = json.loads(response["body"])

        # The sole protected endpoint allowed while must_reset (Req 8.2, 8.3).
        assert response["statusCode"] == 200
        assert body == {"status": "password_changed"}

    dynamo.reset_clients()
    secrets.reset_client()


# --- Scope gating for the limited-scope reset token -------------------------
# The reset token minted by login while must_reset is true carries
# scope=password_reset. It must authenticate POST /api/password (so the
# bootstrap deadlock is broken) but be rejected everywhere else so it can never
# open a session.


@settings(max_examples=100, deadline=None)
@given(route=st.sampled_from(_OTHER_PROTECTED_ROUTES))
def test_reset_scoped_token_is_rejected_on_other_routes(route) -> None:
    method, path = route
    with mock_aws():
        dynamo.reset_clients()
        create_auth_secret(must_reset=True)

        event = authorized_event(method, path, body={}, scope=SCOPE_PASSWORD_RESET)
        response = router.route_http(event)
        body = json.loads(response["body"])

        # A reset-scoped token cannot reach any route but POST /api/password.
        assert response["statusCode"] == 401
        assert body["error"] == "unauthorized"

    dynamo.reset_clients()
    secrets.reset_client()


@settings(max_examples=100, deadline=None)
@given(
    new_password=st.text(
        alphabet=st.characters(min_codepoint=33, max_codepoint=126),
        min_size=12,
        max_size=40,
    ).filter(
        lambda s: any(c.isalpha() for c in s) and any(c.isdigit() for c in s)
    )
)
def test_reset_scoped_token_completes_password_change(new_password: str) -> None:
    with mock_aws():
        dynamo.reset_clients()
        create_auth_secret(must_reset=True)

        event = authorized_event(
            "POST",
            "/api/password",
            body={"new_password": new_password},
            signing_key=DEFAULT_SIGNING_KEY,
            scope=SCOPE_PASSWORD_RESET,
        )
        response = router.route_http(event)
        body = json.loads(response["body"])

        # The reset-scoped token breaks the deadlock: it authenticates the
        # mandatory first password change (Req 8.3, 8.4, 8.5).
        assert response["statusCode"] == 200
        assert body == {"status": "password_changed"}

    dynamo.reset_clients()
    secrets.reset_client()
