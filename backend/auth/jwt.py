"""Task 6.2 — HS256 JWT issue/validate (pure crypto, no AWS I/O).

This module issues and validates the session ``JWT_Token`` used by the
REST_API. Tokens are signed with HS256 using a signing key supplied by the
caller (read from the Auth_Secret elsewhere — this module never touches
Secrets Manager and deliberately does NOT import ``auth/secrets.py``; the
signing key is always passed in as a parameter).

Requirements:
- 7.2: tokens are signed with HS256 using the Auth_Secret signing key.
- 7.3: every token carries an ``exp`` claim with a lifetime between 5 and 60
  minutes from issuance (default 15 minutes).
- 7.8: a token whose ``exp`` is in the past is treated as expired and rejected.

See design.md → Authentication Design → "Login and JWT":
HS256, signed with ``jwt_signing_key``, ``exp`` between 5 and 60 minutes from
issuance (default 15 min).
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Union

# Absolute import: resolves to the top-level PyJWT package, not this module.
import jwt as _pyjwt

__all__ = [
    "ALGORITHM",
    "MIN_LIFETIME_SECONDS",
    "MAX_LIFETIME_SECONDS",
    "DEFAULT_LIFETIME_SECONDS",
    "SCOPE_SESSION",
    "SCOPE_PASSWORD_RESET",
    "DEFAULT_SCOPE",
    "JWTError",
    "InvalidTokenError",
    "ExpiredTokenError",
    "issue_token",
    "validate_token",
]

# HS256 is the only algorithm accepted for signing and verification (Req 7.2).
ALGORITHM = "HS256"

# Lifetime bounds for the ``exp`` claim, expressed in seconds (Req 7.3).
MIN_LIFETIME_SECONDS = 5 * 60  # 5 minutes
MAX_LIFETIME_SECONDS = 60 * 60  # 60 minutes
DEFAULT_LIFETIME_SECONDS = 15 * 60  # 15 minutes

# Token scopes. A ``session`` token is the normal, full-access JWT issued on a
# successful login. A ``password_reset`` token is a limited-scope token issued
# alongside the ``password_reset_required`` login response (Req 7.7): it lets
# the operator break the bootstrap deadlock by authenticating *only* the
# ``POST /api/password`` endpoint and nothing else (see router.auth_middleware).
SCOPE_SESSION = "session"
SCOPE_PASSWORD_RESET = "password_reset"
DEFAULT_SCOPE = SCOPE_SESSION


class JWTError(Exception):
    """Base class for token issuance/validation failures raised by this module."""


class InvalidTokenError(JWTError):
    """Raised when a token is missing, malformed, or fails signature checks (Req 7.6)."""


class ExpiredTokenError(InvalidTokenError):
    """Raised when a token's ``exp`` claim is in the past (Req 7.8).

    Subclasses :class:`InvalidTokenError` so callers that only distinguish
    "rejected" vs "accepted" can catch the broader type, while callers that
    want to report "expired" specifically still can.
    """


def _lifetime_seconds(lifetime: Union[int, _dt.timedelta, None]) -> int:
    """Normalize a caller-supplied lifetime to a bounded number of seconds.

    Accepts ``None`` (use the default), an ``int`` number of seconds, or a
    ``timedelta``. The result is validated against the 5–60 minute bounds
    required by Req 7.3.

    Raises:
        ValueError: if the resulting lifetime falls outside [5, 60] minutes.
    """

    if lifetime is None:
        return DEFAULT_LIFETIME_SECONDS

    if isinstance(lifetime, _dt.timedelta):
        seconds = int(lifetime.total_seconds())
    else:
        seconds = int(lifetime)

    if seconds < MIN_LIFETIME_SECONDS or seconds > MAX_LIFETIME_SECONDS:
        raise ValueError(
            "token lifetime must be between 5 and 60 minutes "
            f"({MIN_LIFETIME_SECONDS}–{MAX_LIFETIME_SECONDS}s); got {seconds}s"
        )
    return seconds


def issue_token(
    subject: str,
    signing_key: str,
    lifetime: Union[int, _dt.timedelta, None] = None,
    *,
    now: Union[_dt.datetime, None] = None,
    scope: str = DEFAULT_SCOPE,
) -> str:
    """Issue an HS256-signed JWT for ``subject``.

    The token carries an ``iat`` (issued-at) claim and an ``exp`` (expiration)
    claim set ``lifetime`` seconds after issuance. ``lifetime`` defaults to 15
    minutes and must resolve to a value within the 5–60 minute bounds
    (Req 7.3). The ``sub`` claim carries the username/subject (Req 7.2).

    A ``scope`` claim records what the token is allowed to do. It defaults to
    :data:`SCOPE_SESSION` (a normal, full-access session token), so existing
    callers keep their exact previous behaviour. Passing
    ``scope=SCOPE_PASSWORD_RESET`` mints a limited-scope reset token that the
    auth middleware only accepts for ``POST /api/password`` (used to break the
    ``must_reset`` bootstrap deadlock — see design.md → "must_reset Bootstrap").

    Args:
        subject: The token subject (the authenticated username).
        signing_key: The HS256 signing key from the Auth_Secret.
        lifetime: Optional token lifetime as seconds or a ``timedelta``.
            Defaults to 15 minutes.
        now: Optional issuance time (for testing/determinism); defaults to the
            current UTC time.
        scope: Optional token scope claim. Defaults to ``"session"``; the other
            recognized value is ``"password_reset"``.

    Returns:
        The encoded JWT as a compact string.

    Raises:
        ValueError: if ``subject`` or ``signing_key`` is empty, or if
            ``lifetime`` is out of bounds.
    """

    if not subject:
        raise ValueError("subject must be a non-empty string")
    if not signing_key:
        raise ValueError("signing_key must be a non-empty string")

    seconds = _lifetime_seconds(lifetime)

    issued_at = now if now is not None else _dt.datetime.now(_dt.timezone.utc)
    # Normalize naive datetimes to UTC so the epoch conversion is unambiguous.
    if issued_at.tzinfo is None:
        issued_at = issued_at.replace(tzinfo=_dt.timezone.utc)

    expires_at = issued_at + _dt.timedelta(seconds=seconds)

    payload = {
        "sub": subject,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "scope": scope,
    }

    return _pyjwt.encode(payload, signing_key, algorithm=ALGORITHM)


def validate_token(token: str, signing_key: str) -> dict[str, Any]:
    """Validate an HS256 JWT and return its decoded payload.

    Verifies the HS256 signature against ``signing_key`` and enforces the
    ``exp`` claim: a token whose expiration is in the past is treated as
    expired (Req 7.8). Any missing, malformed, or signature-invalid token is
    rejected (Req 7.6).

    Args:
        token: The encoded JWT string. A missing/empty token is rejected.
        signing_key: The HS256 signing key from the Auth_Secret.

    Returns:
        The decoded token payload (claims) on success. The payload includes the
        ``scope`` claim when the token carries one; tokens minted before scopes
        existed (or without an explicit scope) simply omit it, and callers
        should treat a missing scope as :data:`SCOPE_SESSION`.

    Raises:
        ExpiredTokenError: if the token's ``exp`` is in the past.
        InvalidTokenError: if the token is missing, malformed, or the signature
            does not verify.
    """

    if not token or not isinstance(token, str):
        raise InvalidTokenError("token is missing")
    if not signing_key:
        raise InvalidTokenError("signing key is missing")

    try:
        return _pyjwt.decode(
            token,
            signing_key,
            algorithms=[ALGORITHM],
            options={"require": ["exp"]},
        )
    except _pyjwt.ExpiredSignatureError as exc:
        raise ExpiredTokenError("token has expired") from exc
    except _pyjwt.InvalidTokenError as exc:
        # Covers bad signature, malformed token, missing required claims, etc.
        raise InvalidTokenError(f"token is invalid: {exc}") from exc
