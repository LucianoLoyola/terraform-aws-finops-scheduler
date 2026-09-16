"""Unit tests for Auth_Secret access + bcrypt hashing (Task 6.1).

Covers, against a moto ``secretsmanager`` backend:
- Create the secret, read it back as a dict with the expected shape (Req 7.1).
- ``verify_password`` accepts the correct password and rejects a wrong one.
- ``set_password`` rehashes the new password and clears ``must_reset``
  (round-trip: the written hash verifies and ``must_reset`` is false) (Req 8.4, 8.5).
- The secret id is resolved from the ``AUTH_SECRET_ID`` environment variable.
"""

from __future__ import annotations

import json

import boto3
from moto import mock_aws

from auth import secrets

REGION = "us-east-1"


# --- helpers ----------------------------------------------------------------


def _create_secret(name: str, payload: dict) -> None:
    """Create the Auth_Secret in the (moto) backend with ``payload`` as JSON."""
    boto3.client("secretsmanager", region_name=REGION).create_secret(
        Name=name,
        SecretString=json.dumps(payload),
    )


def _bootstrap_payload(password_hash: str = "$2b$12$placeholderplaceholderpl") -> dict:
    return {
        "username": "ops",
        "password_hash": password_hash,
        "jwt_signing_key": "signing-key-abc",
        "must_reset": True,
    }


# --- Req 7.1: create + read the secret as a dict ----------------------------


def test_get_secret_returns_parsed_dict(monkeypatch) -> None:
    monkeypatch.setenv(secrets.AUTH_SECRET_ENV_VAR, "finops/auth")
    with mock_aws():
        secrets.reset_client()
        payload = _bootstrap_payload()
        _create_secret("finops/auth", payload)

        loaded = secrets.get_secret()
        assert loaded == payload
        assert set(secrets.SECRET_FIELDS).issubset(loaded.keys())
        assert loaded["must_reset"] is True
    secrets.reset_client()


def test_secret_id_resolves_from_env(monkeypatch) -> None:
    monkeypatch.setenv(secrets.AUTH_SECRET_ENV_VAR, "arn:aws:secretsmanager:...:auth")
    assert secrets.secret_id() == "arn:aws:secretsmanager:...:auth"
    monkeypatch.delenv(secrets.AUTH_SECRET_ENV_VAR, raising=False)
    assert secrets.secret_id() == "Auth_Secret"


# --- password verify: correct vs incorrect ----------------------------------


def test_verify_password_correct_and_incorrect() -> None:
    hashed = secrets.hash_password("Sup3rSecretPass")
    assert hashed.startswith("$2")
    assert secrets.verify_password("Sup3rSecretPass", hashed) is True
    assert secrets.verify_password("wrong-password", hashed) is False


def test_verify_password_handles_empty_or_malformed_hash() -> None:
    assert secrets.verify_password("anything", "") is False
    assert secrets.verify_password("anything", "not-a-bcrypt-hash") is False


# --- Req 8.4 / 8.5: set_password rehashes + clears must_reset ----------------


def test_set_password_rehashes_and_clears_must_reset(monkeypatch) -> None:
    monkeypatch.setenv(secrets.AUTH_SECRET_ENV_VAR, "finops/auth")
    with mock_aws():
        secrets.reset_client()
        original_hash = secrets.hash_password("Initial0Password")
        _create_secret("finops/auth", _bootstrap_payload(original_hash))

        updated = secrets.set_password("MyN3wPassword123")

        # Returned dict reflects the change.
        assert updated["must_reset"] is False
        assert updated["password_hash"] != original_hash
        # Other fields are preserved.
        assert updated["username"] == "ops"
        assert updated["jwt_signing_key"] == "signing-key-abc"

        # The change was actually persisted to the secret store.
        persisted = secrets.get_secret()
        assert persisted["must_reset"] is False
        assert secrets.verify_password("MyN3wPassword123", persisted["password_hash"])
        assert not secrets.verify_password("Initial0Password", persisted["password_hash"])
    secrets.reset_client()


def test_set_password_with_supplied_secret_avoids_read(monkeypatch) -> None:
    monkeypatch.setenv(secrets.AUTH_SECRET_ENV_VAR, "finops/auth")
    with mock_aws():
        secrets.reset_client()
        _create_secret("finops/auth", _bootstrap_payload())

        supplied = _bootstrap_payload("$2b$12$anotherplaceholdervalue")
        updated = secrets.set_password("Fresh1Password!!", secret=supplied)

        assert updated["must_reset"] is False
        assert secrets.verify_password("Fresh1Password!!", updated["password_hash"])
        # Persisted value matches the round-trip.
        persisted = secrets.get_secret()
        assert persisted["password_hash"] == updated["password_hash"]
    secrets.reset_client()
