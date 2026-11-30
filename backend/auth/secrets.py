"""Task 6.1 — Auth_Secret access and bcrypt password hashing.

This module owns all I/O with the AWS Secrets Manager **Auth_Secret** and the
password hashing/verification primitives built on ``passlib`` bcrypt. It is the
single place that knows the *shape* of the secret and how to read/rewrite it.

Auth_Secret shape (design.md "Auth Secret Shape", Req 7.1)::

    {
      "username":        "ops",
      "password_hash":   "$2b$...",     # bcrypt via passlib
      "jwt_signing_key": "<random>",    # HS256 key
      "must_reset":      true           # true after Terraform bootstrap
    }

Responsibilities:

- Resolve the secret id/ARN from the environment (``AUTH_SECRET_ID``) so the
  physical secret name is never hard-coded (mirrors ``dynamo.table_name``).
- Expose a lazily-created, process-cached boto3 ``secretsmanager`` client with a
  :func:`reset_client` hook so tests can install a moto backend after import
  (mirrors ``dynamo.py`` / ``ec2_service.py``).
- Read the secret as a plain ``dict`` (:func:`get_secret`) and rewrite it
  (:func:`put_secret`) via ``PutSecretValue`` (Req 8.4).
- Hash a new password (:func:`hash_password`) and verify a candidate password
  against a stored hash (:func:`verify_password`).
- :func:`set_password` — the high-level password-change helper: it rehashes the
  new password with bcrypt, rewrites the secret, and sets ``must_reset`` to
  ``false`` (Req 8.4, 8.5). Other secret fields are preserved.

This module deliberately does **not** import or touch ``auth/jwt.py``; JWT
issue/validate lives there. It only stores/reads the ``jwt_signing_key`` field.

Requirements: 7.1, 8.4, 8.5.
"""

from __future__ import annotations

import json
import os
from typing import Any, Optional

import boto3
from passlib.context import CryptContext

__all__ = [
    "AUTH_SECRET_ENV_VAR",
    "SECRET_FIELDS",
    "PLACEHOLDER_PASSWORD_HASH",
    "get_secretsmanager_client",
    "reset_client",
    "secret_id",
    "get_secret",
    "put_secret",
    "hash_password",
    "verify_password",
    "set_password",
]

# Environment variable holding the Auth_Secret id/ARN. Terraform injects this
# into the Lambda; we read it here so the physical name is never hard-coded.
AUTH_SECRET_ENV_VAR = "AUTH_SECRET_ID"

# The four fields that make up the Auth_Secret (design.md "Auth Secret Shape").
SECRET_FIELDS = ("username", "password_hash", "jwt_signing_key", "must_reset")

# Literal value Terraform writes into `password_hash` at bootstrap, since it
# cannot compute a bcrypt hash natively (secrets.tf). While this placeholder is
# present AND must_reset is true, the router authenticates against the
# plaintext `initial_password` field instead of bcrypt-verifying this string
# (which could never match any real hash). Cleared on the first set_password.
PLACEHOLDER_PASSWORD_HASH = "PLACEHOLDER_SET_ON_FIRST_LOGIN"

# bcrypt hashing context (Req 8.4). ``deprecated="auto"`` lets us transparently
# rehash if the configured rounds ever change; only bcrypt is enabled.
_pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Lazily-created, process-cached Secrets Manager client (mirrors dynamo.py /
# ec2_service.py so tests can install a moto backend after import).
_client = None


# --- boto3 client (lazily created, cached per process) ----------------------


def get_secretsmanager_client():
    """Return a cached boto3 Secrets Manager *client* handle."""
    global _client
    if _client is None:
        _client = boto3.client("secretsmanager")
    return _client


def reset_client() -> None:
    """Clear the cached Secrets Manager client.

    Primarily used by tests so a mocked/moto backend can be installed after
    this module has already been imported.
    """
    global _client
    _client = None


# --- secret id resolution ---------------------------------------------------


def secret_id() -> str:
    """Return the Auth_Secret id/ARN from the environment.

    Read from ``AUTH_SECRET_ID``; if unset, falls back to the logical name
    ``"Auth_Secret"`` so local/test setups (e.g. moto) can create the secret by
    that name.
    """
    return os.environ.get(AUTH_SECRET_ENV_VAR, "Auth_Secret")


# --- read / write -----------------------------------------------------------


def get_secret() -> dict[str, Any]:
    """Read the Auth_Secret and return it parsed as a ``dict``.

    Calls ``GetSecretValue`` and JSON-decodes the ``SecretString``. Raises
    ``json.JSONDecodeError`` if the stored value is not valid JSON and the
    underlying botocore exceptions on API failure (caller decides how to
    surface those).
    """
    response = get_secretsmanager_client().get_secret_value(SecretId=secret_id())
    return json.loads(response["SecretString"])


def put_secret(secret: dict[str, Any]) -> None:
    """Rewrite the Auth_Secret with ``secret`` (Req 8.4).

    Serializes the mapping to JSON and stores it via ``PutSecretValue``. The
    given mapping is written as-is; callers are responsible for supplying the
    full, well-formed secret shape.
    """
    get_secretsmanager_client().put_secret_value(
        SecretId=secret_id(),
        SecretString=json.dumps(secret),
    )


# --- password hashing / verification ----------------------------------------


def hash_password(password: str) -> str:
    """Return a bcrypt hash of ``password`` (Req 8.4)."""
    return _pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Return ``True`` iff ``password`` matches the stored bcrypt ``password_hash``.

    Never raises for a malformed/empty stored hash — an unusable hash simply
    fails verification and returns ``False`` (no user disclosure, Req 7.4).
    """
    if not password_hash:
        return False
    try:
        return _pwd_context.verify(password, password_hash)
    except ValueError:
        # Malformed stored hash (e.g. not a recognized bcrypt string).
        return False


# --- high-level password change ---------------------------------------------


def set_password(new_password: str, *, secret: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Rehash ``new_password``, rewrite the secret, and clear ``must_reset``.

    This is the password-change round-trip (Req 8.4, 8.5):

    1. Read the current secret (unless one is supplied via ``secret``) so the
       other fields (``username``, ``jwt_signing_key``) are preserved.
    2. Replace ``password_hash`` with a fresh bcrypt hash of ``new_password``.
    3. Set ``must_reset`` to ``False``.
    4. Rewrite the secret with :func:`put_secret`.

    Returns the updated secret dict that was written. Password *policy*
    validation (length/character rules, Req 8.6) is enforced by the calling
    endpoint (Task 6.9); this helper performs the hashing + persistence only.
    """
    current = dict(secret) if secret is not None else get_secret()
    current["password_hash"] = hash_password(new_password)
    current["must_reset"] = False
    put_secret(current)
    return current
