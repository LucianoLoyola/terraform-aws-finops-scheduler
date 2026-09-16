# Feature: aws-finops-scheduler, Property 22: Invalid, missing, or expired tokens are rejected without processing
"""Task 6.4 — property test for token rejection.

Property 22: Invalid, missing, or expired tokens are rejected without processing.
Validates: Requirements 7.5, 7.6, 7.8.

For any missing, tampered/invalid, or past-``exp`` token, ``validate_token``
SHALL reject it by raising an ``InvalidTokenError`` (``ExpiredTokenError`` is a
subclass) and SHALL NOT return a payload. The "operation is not processed"
guarantee at the middleware layer (Req 7.5) is covered by the middleware task;
here we anchor it on ``validate_token`` refusing to yield a valid payload for
any such token.
"""

from __future__ import annotations

import datetime as _dt

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from auth.jwt import (
    InvalidTokenError,
    issue_token,
    validate_token,
)

signing_keys = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=32,
    max_size=128,
)

usernames = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=1,
    max_size=64,
)

# Missing tokens: empty / whitespace-only / obviously non-JWT garbage.
missing_or_garbage_tokens = st.one_of(
    st.just(""),
    st.text(alphabet=" \t\n", min_size=0, max_size=5),
    st.text(min_size=1, max_size=40),  # arbitrary non-JWT text
)


@settings(max_examples=100)
@given(token=missing_or_garbage_tokens, signing_key=signing_keys)
def test_missing_or_malformed_tokens_are_rejected(
    token: str, signing_key: str
) -> None:
    # Missing / malformed tokens never yield a payload (Req 7.6).
    with pytest.raises(InvalidTokenError):
        validate_token(token, signing_key)


@settings(max_examples=100)
@given(
    subject=usernames,
    signing_key=signing_keys,
    tamper_index=st.integers(min_value=0, max_value=1000),
    tamper_char=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789"),
)
def test_tampered_tokens_are_rejected(
    subject: str, signing_key: str, tamper_index: int, tamper_char: str
) -> None:
    token = issue_token(subject, signing_key)

    # Flip a character somewhere in the token to invalidate the signature/body.
    idx = tamper_index % len(token)
    original = token[idx]
    replacement = tamper_char if tamper_char != original else "~"
    tampered = token[:idx] + replacement + token[idx + 1 :]

    if tampered == token:
        return  # extremely unlikely; nothing was actually changed

    with pytest.raises(InvalidTokenError):
        validate_token(tampered, signing_key)


@settings(max_examples=100)
@given(
    subject=usernames,
    signing_key=signing_keys,
    wrong_key=signing_keys,
)
def test_wrong_signing_key_is_rejected(
    subject: str, signing_key: str, wrong_key: str
) -> None:
    # A token verified with a different key must be rejected (Req 7.6).
    if wrong_key == signing_key:
        return
    token = issue_token(subject, signing_key)
    with pytest.raises(InvalidTokenError):
        validate_token(token, wrong_key)


@settings(max_examples=100)
@given(
    subject=usernames,
    signing_key=signing_keys,
    age_seconds=st.integers(min_value=1, max_value=86_400),
)
def test_past_exp_tokens_are_rejected_as_expired(
    subject: str, signing_key: str, age_seconds: int
) -> None:
    # Issue a token whose issuance time is far enough in the past that its
    # ``exp`` (issuance + lifetime) is already behind "now" (Req 7.8).
    lifetime = 300  # 5 minutes
    issued_at = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(
        seconds=age_seconds + lifetime
    )
    token = issue_token(subject, signing_key, lifetime, now=issued_at)

    # ExpiredTokenError is an InvalidTokenError, so this catches both concepts.
    with pytest.raises(InvalidTokenError):
        validate_token(token, signing_key)
