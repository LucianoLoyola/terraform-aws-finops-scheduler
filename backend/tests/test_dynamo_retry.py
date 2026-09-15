# Feature: aws-finops-scheduler, Property 20: Persistence retries up to three times then errors
"""Property test for the DynamoDB retry-up-to-3 wrapper (Task 2.4).

**Property 20: Persistence retries up to three times then errors**
**Validates: Requirements 11.5**

For any sequence of transient DynamoDB failures on a read or write, the
operation succeeds if a success occurs within 3 attempts, otherwise a
persistence error is raised; the total number of attempts never exceeds 3, and
the affected record is left unmodified on failure.

The transient client is mocked to fail ``n`` times (0..4) and then succeed. The
test asserts:
- success iff ``n < MAX_ATTEMPTS`` (a success lands within 3 attempts),
- attempts are counted and never exceed ``MAX_ATTEMPTS`` (3),
- a backing "record" is left unmodified whenever the operation ultimately fails.
"""

from __future__ import annotations

import pytest
from botocore.exceptions import ClientError
from hypothesis import given, settings
from hypothesis import strategies as st

from repositories import dynamo
from repositories.dynamo import MAX_ATTEMPTS, PersistenceError, with_retry


def _client_error() -> ClientError:
    """A representative transient DynamoDB error."""
    return ClientError(
        {
            "Error": {
                "Code": "ProvisionedThroughputExceededException",
                "Message": "transient",
            }
        },
        "PutItem",
    )


class _FlakyOperation:
    """A read/write that fails ``fail_count`` times, then writes a record.

    Tracks the number of attempts and only mutates ``record`` on the attempt
    that actually succeeds — mirroring how a real DynamoDB call leaves the item
    unmodified when it raises.
    """

    def __init__(self, fail_count: int, record: dict) -> None:
        self.fail_count = fail_count
        self.record = record
        self.attempts = 0

    def __call__(self) -> str:
        self.attempts += 1
        if self.attempts <= self.fail_count:
            raise _client_error()
        # Success path: perform the (idempotent) write.
        self.record["written"] = True
        return "ok"


@settings(max_examples=100)
@given(fail_count=st.integers(min_value=0, max_value=4))
def test_persistence_retries_up_to_three_then_errors(fail_count: int) -> None:
    record = {"written": False}
    op = _FlakyOperation(fail_count, record)

    if fail_count < MAX_ATTEMPTS:
        # A success occurs within 3 attempts -> operation succeeds.
        result = with_retry(op, name="write")
        assert result == "ok"
        # Attempts equal the failures plus the one successful call.
        assert op.attempts == fail_count + 1
        assert record["written"] is True
    else:
        # Never succeeds within the budget -> persistence error.
        with pytest.raises(PersistenceError) as exc_info:
            with_retry(op, name="write")
        assert exc_info.value.attempts == MAX_ATTEMPTS
        # Record left unmodified on failure (Req 11.5).
        assert record["written"] is False

    # Invariant across all cases: attempts NEVER exceed the ceiling of 3.
    assert op.attempts <= MAX_ATTEMPTS


# --- Companion unit tests (concrete edge cases) -----------------------------


def test_immediate_success_uses_a_single_attempt() -> None:
    calls = {"n": 0}

    def op() -> int:
        calls["n"] += 1
        return 42

    assert with_retry(op, name="read") == 42
    assert calls["n"] == 1


def test_always_failing_stops_at_three_attempts() -> None:
    calls = {"n": 0}

    def op():
        calls["n"] += 1
        raise _client_error()

    with pytest.raises(PersistenceError):
        with_retry(op, name="write")
    assert calls["n"] == MAX_ATTEMPTS


def test_non_transient_error_is_not_retried() -> None:
    calls = {"n": 0}

    def op():
        calls["n"] += 1
        raise ValueError("caller bug")

    with pytest.raises(ValueError):
        with_retry(op, name="write")
    assert calls["n"] == 1


def test_table_name_reads_env_then_defaults_to_logical(monkeypatch) -> None:
    monkeypatch.delenv("RULES_TABLE", raising=False)
    assert dynamo.table_name("rules") == "rules"
    monkeypatch.setenv("RULES_TABLE", "prod-rules")
    assert dynamo.table_name("rules") == "prod-rules"


def test_marshalling_round_trip_handles_floats_and_bools() -> None:
    original = {"a": 1.5, "b": True, "c": [2.0, 3], "d": {"e": 4.25}}
    stored = dynamo.to_dynamo(original)
    restored = dynamo.from_dynamo(stored)
    assert restored == {"a": 1.5, "b": True, "c": [2, 3], "d": {"e": 4.25}}
