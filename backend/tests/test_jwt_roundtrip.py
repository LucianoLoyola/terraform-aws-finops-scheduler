# Feature: aws-finops-scheduler, Property 21: JWT issue/validate round-trip with bounded expiry
"""Task 6.3 — property test for JWT issue/validate round-trip with bounded expiry.

Property 21: JWT issue/validate round-trip with bounded expiry.
Validates: Requirements 7.2, 7.3.

For any valid credentials (username + signing key), the issued HS256 token
SHALL validate against the signing key, its subject SHALL match the user, and
the token's ``exp − iat`` SHALL fall between 5 and 60 minutes.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from auth.jwt import (
    MAX_LIFETIME_SECONDS,
    MIN_LIFETIME_SECONDS,
    issue_token,
    validate_token,
)

# Usernames: non-empty printable subjects.
usernames = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=1,
    max_size=64,
)

# Signing keys: >= 32 bytes so PyJWT does not emit an insecure-key-length
# warning and to mirror the random key produced by Terraform.
signing_keys = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=32,
    max_size=128,
)

# Lifetimes bounded by the requirement window [5, 60] minutes.
lifetimes = st.integers(min_value=MIN_LIFETIME_SECONDS, max_value=MAX_LIFETIME_SECONDS)


@settings(max_examples=100)
@given(subject=usernames, signing_key=signing_keys, lifetime=lifetimes)
def test_issue_validate_roundtrip_with_bounded_expiry(
    subject: str, signing_key: str, lifetime: int
) -> None:
    token = issue_token(subject, signing_key, lifetime)

    payload = validate_token(token, signing_key)

    # Round-trip: token validates against the key and subject matches (Req 7.2).
    assert payload["sub"] == subject

    # exp − iat equals the requested lifetime and lies within [5, 60] min (Req 7.3).
    delta = payload["exp"] - payload["iat"]
    assert delta == lifetime
    assert MIN_LIFETIME_SECONDS <= delta <= MAX_LIFETIME_SECONDS


@settings(max_examples=100)
@given(subject=usernames, signing_key=signing_keys)
def test_default_lifetime_is_within_bounds(subject: str, signing_key: str) -> None:
    # Default lifetime (15 min) also validates and stays within bounds (Req 7.3).
    token = issue_token(subject, signing_key)

    payload = validate_token(token, signing_key)

    delta = payload["exp"] - payload["iat"]
    assert MIN_LIFETIME_SECONDS <= delta <= MAX_LIFETIME_SECONDS
    assert payload["sub"] == subject
