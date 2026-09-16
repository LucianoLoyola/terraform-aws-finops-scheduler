"""Task 2.5 — repository for the ``config`` table (read/write + login tracking).

Persistence layer over the ``config`` DynamoDB table (PK ``key``). Stores
arbitrary configuration values (e.g. ``history_ttl_days``) and the per-username
login-attempt state used by the later rate-limiting feature (Req 7.9).

All operations go through :func:`dynamo.with_retry` (retry-up-to-3, Req 11.5)
and resolve the physical table name from configuration/env (Req 11.4). Items are
stored as ``{"key": <key>, "value": <value>}`` and this module returns the
``value`` directly so callers work with plain Python values.
"""

from __future__ import annotations

import time
from typing import Any, Optional

from . import dynamo

__all__ = [
    "get",
    "put",
    "delete",
    "LOGIN_ATTEMPT_PREFIX",
    "record_login_failure",
    "reset_login_attempts",
    "get_login_attempts",
]

# Logical table this repository owns.
_TABLE = "config"

# Config keys tracking login attempts are namespaced per username with this
# prefix so they never collide with ordinary configuration keys.
LOGIN_ATTEMPT_PREFIX = "login_attempts:"


def _table():
    """Return the boto3 ``Table`` for the configured ``config`` table (Req 11.4)."""
    return dynamo.get_table(_TABLE)


def get(key: str, default: Any = None) -> Any:
    """Return the stored value for ``key`` or ``default`` if absent."""

    def _op():
        return _table().get_item(Key={"key": key})

    resp = dynamo.with_retry(_op, name="config.get")
    item = resp.get("Item")
    if item is None:
        return default
    return dynamo.from_dynamo(item).get("value", default)


def put(key: str, value: Any) -> None:
    """Store ``value`` under ``key`` (full overwrite). Retried up to 3 times."""
    item = dynamo.to_dynamo({"key": key, "value": value})
    dynamo.with_retry(lambda: _table().put_item(Item=item), name="config.put")


def delete(key: str) -> None:
    """Delete the config entry for ``key`` (idempotent). Retried up to 3 times."""
    dynamo.with_retry(
        lambda: _table().delete_item(Key={"key": key}), name="config.delete"
    )


# --- Login-attempt tracking (supports later rate limiting, Req 7.9) ---------


def _attempt_key(username: str) -> str:
    """Return the config key holding login-attempt state for ``username``."""
    return f"{LOGIN_ATTEMPT_PREFIX}{username}"


def get_login_attempts(username: str) -> dict[str, Any]:
    """Return the login-attempt record for ``username``.

    Shape: ``{"count": int, "first_attempt_epoch": int}``. Returns a zeroed
    record when no failures have been recorded yet.
    """
    stored = get(_attempt_key(username))
    if not isinstance(stored, dict):
        return {"count": 0, "first_attempt_epoch": 0}
    return {
        "count": int(stored.get("count", 0)),
        "first_attempt_epoch": int(stored.get("first_attempt_epoch", 0)),
    }


def record_login_failure(
    username: str, *, now_epoch: Optional[int] = None, window_seconds: int = 900
) -> dict[str, Any]:
    """Record a failed login for ``username`` and return the updated state.

    Counts consecutive failures within a sliding window (default 15 minutes =
    900s). When the previous window has elapsed, the counter restarts at 1 with
    a fresh window start. This is the state a lockout policy later reads to
    enforce the 5-failures-per-15-minutes rule (Req 7.9).
    """
    now = int(time.time()) if now_epoch is None else int(now_epoch)
    current = get_login_attempts(username)
    first = current["first_attempt_epoch"]

    if first == 0 or (now - first) > window_seconds:
        # Fresh window.
        updated = {"count": 1, "first_attempt_epoch": now}
    else:
        updated = {"count": current["count"] + 1, "first_attempt_epoch": first}

    put(_attempt_key(username), updated)
    return updated


def reset_login_attempts(username: str) -> None:
    """Clear login-attempt state for ``username`` (e.g. after a success)."""
    delete(_attempt_key(username))
