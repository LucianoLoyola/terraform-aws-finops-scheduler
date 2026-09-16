"""DynamoDB base client, marshalling helpers, and retry-up-to-3 wrapper.

This module owns the low-level DynamoDB access used by the concrete
repositories (``rules_repo``, ``history_repo``, ``config_repo``). It is kept
deliberately **agnostic of the domain models** — it operates on plain ``dict``
items so it can be reused by any repository without importing model classes.

Responsibilities (Task 2.3, Req 11.5):
- Resolve the three table names (``rules``, ``history``, ``config``) from the
  environment/configuration.
- Expose lazily-created boto3 DynamoDB ``resource`` / ``client`` handles and a
  per-table ``Table`` accessor.
- Provide marshalling helpers that make Python values safe for the DynamoDB
  document API (notably converting ``float`` to ``Decimal`` and back).
- Provide :func:`with_retry`, a wrapper that retries a read/write operation up
  to 3 total attempts, then raises :class:`PersistenceError`. The total number
  of attempts NEVER exceeds 3, and on failure the affected record is left
  unmodified (the wrapper performs no mutation of its own — it only invokes the
  supplied callable, which either fully succeeds or raises).
"""

from __future__ import annotations

import decimal
import os
from typing import Any, Callable, Mapping, Optional, TypeVar

import boto3
from botocore.exceptions import BotoCoreError, ClientError

__all__ = [
    "PersistenceError",
    "MAX_ATTEMPTS",
    "TABLE_ENV_VARS",
    "table_name",
    "get_resource",
    "get_client",
    "get_table",
    "reset_clients",
    "to_dynamo",
    "from_dynamo",
    "with_retry",
]

# Total attempts allowed for a single read/write before we give up (Req 11.5).
# This is a hard ceiling: the operation is tried at most this many times.
MAX_ATTEMPTS = 3

# Logical table -> environment variable holding its physical name. Terraform
# injects these into the Lambda (compute.tf); repos read them from here so the
# physical names are never hard-coded (Req 11.3, 11.4).
TABLE_ENV_VARS: dict[str, str] = {
    "rules": "RULES_TABLE",
    "history": "HISTORY_TABLE",
    "config": "CONFIG_TABLE",
}

T = TypeVar("T")


class PersistenceError(RuntimeError):
    """Raised when a DynamoDB read/write fails after ``MAX_ATTEMPTS`` tries.

    Signals a persistence failure to callers (Req 11.5). Carries the number of
    attempts made and the last underlying error for diagnostics/logging. The
    error message is intentionally generic so it can be surfaced without
    leaking internal detail at the REST boundary.
    """

    def __init__(
        self,
        operation: str,
        attempts: int,
        last_error: Optional[BaseException] = None,
    ) -> None:
        self.operation = operation
        self.attempts = attempts
        self.last_error = last_error
        super().__init__(
            f"persistence_failure: operation={operation!r} failed after "
            f"{attempts} attempt(s)"
        )


# --- Table-name resolution --------------------------------------------------


def table_name(logical: str) -> str:
    """Return the physical DynamoDB table name for a logical table.

    ``logical`` is one of ``"rules"``, ``"history"``, ``"config"``. The name is
    read from the corresponding environment variable (see ``TABLE_ENV_VARS``);
    if that variable is unset, the logical name is used as a sensible default so
    local/test setups (e.g. moto) can create tables by their logical name.
    """
    try:
        env_var = TABLE_ENV_VARS[logical]
    except KeyError:  # pragma: no cover - programmer error
        raise ValueError(f"unknown logical table: {logical!r}") from None
    return os.environ.get(env_var, logical)


# --- boto3 handles (lazily created, cached per process) ---------------------

_resource = None
_client = None


def get_resource():
    """Return a cached DynamoDB *resource* handle (document API)."""
    global _resource
    if _resource is None:
        _resource = boto3.resource("dynamodb")
    return _resource


def get_client():
    """Return a cached DynamoDB *client* handle (low-level API)."""
    global _client
    if _client is None:
        _client = boto3.client("dynamodb")
    return _client


def get_table(logical: str):
    """Return the boto3 ``Table`` for a logical table name."""
    return get_resource().Table(table_name(logical))


def reset_clients() -> None:
    """Clear the cached boto3 handles.

    Primarily used by tests so a mocked/moto backend can be installed after
    this module has already been imported.
    """
    global _resource, _client
    _resource = None
    _client = None


# --- Marshalling helpers ----------------------------------------------------


def to_dynamo(value: T) -> Any:
    """Recursively convert a Python value into a DynamoDB-safe value.

    The DynamoDB document API cannot store ``float`` — numbers must be
    ``Decimal``. This walks mappings/sequences and converts floats accordingly,
    leaving other types untouched. Returns a new structure; the input is not
    mutated.
    """
    if isinstance(value, bool):
        # bool is a subclass of int; keep it as-is (stored as DynamoDB BOOL).
        return value
    if isinstance(value, float):
        # Route through str to avoid binary float artefacts in the Decimal.
        return decimal.Decimal(str(value))
    if isinstance(value, Mapping):
        return {k: to_dynamo(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_dynamo(v) for v in value]
    return value


def from_dynamo(value: Any) -> Any:
    """Recursively convert a DynamoDB item back into plain Python values.

    Converts ``Decimal`` to ``int`` when integral, otherwise ``float``. Walks
    mappings and lists. Returns a new structure; the input is not mutated.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, decimal.Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    if isinstance(value, Mapping):
        return {k: from_dynamo(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [from_dynamo(v) for v in value]
    return value


# --- Retry wrapper (Req 11.5) -----------------------------------------------

# Errors we treat as (potentially) transient and therefore worth retrying.
_RETRYABLE_ERRORS = (ClientError, BotoCoreError)


def with_retry(operation: Callable[[], T], *, name: str = "operation") -> T:
    """Run ``operation`` retrying up to ``MAX_ATTEMPTS`` (3) times.

    Behavior (Req 11.5 / Property 20):
    - Invokes ``operation`` and returns its result on the first success.
    - If it raises a transient DynamoDB error, retries, up to a hard ceiling of
      ``MAX_ATTEMPTS`` *total* attempts.
    - If all attempts fail, raises :class:`PersistenceError` carrying the number
      of attempts made and the last underlying error.
    - The total number of attempts NEVER exceeds ``MAX_ATTEMPTS``.
    - This wrapper performs no mutation itself; the affected record is left
      unmodified on failure because the failing ``operation`` never completed.

    Non-transient exceptions (e.g. a ``ValueError`` from the caller's own
    logic) propagate immediately and are not retried.
    """
    last_error: Optional[BaseException] = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return operation()
        except _RETRYABLE_ERRORS as exc:
            last_error = exc
            # If this was the final permitted attempt, stop and surface the
            # persistence failure — do not exceed MAX_ATTEMPTS.
            if attempt >= MAX_ATTEMPTS:
                break
    raise PersistenceError(name, MAX_ATTEMPTS, last_error)
