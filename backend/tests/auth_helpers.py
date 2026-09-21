"""Shared test helpers for authenticated REST routes (Task 6.5).

Once the auth middleware enforces JWT over every ``/api/*`` route except the
public allowlist (``GET /api/health``, ``POST /api/login``), integration tests
that drive protected routes through ``router.route_http`` must present a valid
token and an Auth_Secret the middleware can read.

These helpers create a moto-backed Auth_Secret and mint a valid bearer token so
tests can focus on the route behaviour rather than the auth plumbing. They must
be used inside an active ``moto.mock_aws()`` context.
"""

from __future__ import annotations

import json
from typing import Any, Optional

import boto3

from auth import secrets
from auth.jwt import SCOPE_SESSION, issue_token

REGION = "us-east-1"

DEFAULT_USERNAME = "ops"
DEFAULT_PASSWORD = "Sup3rSecretPass"
DEFAULT_SIGNING_KEY = "test-signing-key-abcdefghijklmnopqrstuvwx"


def create_auth_secret(
    *,
    username: str = DEFAULT_USERNAME,
    password: str = DEFAULT_PASSWORD,
    signing_key: str = DEFAULT_SIGNING_KEY,
    must_reset: bool = False,
    name: str = "Auth_Secret",
) -> dict[str, Any]:
    """Create the Auth_Secret in the (moto) backend and return its payload.

    The password is stored as a real bcrypt hash so ``verify_password`` behaves
    exactly as in production. Resets the cached Secrets Manager client so the
    moto backend is used.
    """
    secrets.reset_client()
    payload = {
        "username": username,
        "password_hash": secrets.hash_password(password),
        "jwt_signing_key": signing_key,
        "must_reset": must_reset,
    }
    boto3.client("secretsmanager", region_name=REGION).create_secret(
        Name=name,
        SecretString=json.dumps(payload),
    )
    return payload


def bearer_token(
    *,
    subject: str = DEFAULT_USERNAME,
    signing_key: str = DEFAULT_SIGNING_KEY,
    scope: str = SCOPE_SESSION,
) -> str:
    """Mint a valid HS256 token for ``subject`` signed with ``signing_key``.

    ``scope`` defaults to a normal session token; pass
    ``scope=SCOPE_PASSWORD_RESET`` to mint a limited-scope reset token.
    """
    return issue_token(subject, signing_key, scope=scope)


def auth_headers(
    *,
    subject: str = DEFAULT_USERNAME,
    signing_key: str = DEFAULT_SIGNING_KEY,
    scope: str = SCOPE_SESSION,
) -> dict[str, str]:
    """Return request headers carrying a valid ``Authorization: Bearer`` token."""
    token = bearer_token(subject=subject, signing_key=signing_key, scope=scope)
    return {"Authorization": f"Bearer {token}"}


def authorized_event(
    method: str,
    path: str,
    *,
    body: Optional[Any] = None,
    subject: str = DEFAULT_USERNAME,
    signing_key: str = DEFAULT_SIGNING_KEY,
    scope: str = SCOPE_SESSION,
) -> dict[str, Any]:
    """Build an API-Gateway-shaped event with a valid bearer token.

    ``body`` is JSON-encoded when it is a dict/list; strings are passed through.
    ``scope`` selects the token scope (session by default).
    """
    event: dict[str, Any] = {
        "httpMethod": method,
        "path": path,
        "headers": auth_headers(subject=subject, signing_key=signing_key, scope=scope),
    }
    if body is not None:
        event["body"] = body if isinstance(body, str) else json.dumps(body)
    return event
