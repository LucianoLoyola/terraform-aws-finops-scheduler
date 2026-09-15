"""Task 2.5 — repository for the ``history`` table (put + query-by-recency).

Persistence layer over the ``history`` DynamoDB table (PK ``event_id``). Two
responsibilities:

- :func:`put` writes a :class:`~domain.history.HistoryEvent` (Req 6.1). A write
  failure that survives the retry budget surfaces a **history-write** error
  (:class:`HistoryWriteError`) so the REST boundary can return an error response
  indicating the history write failure (Req 6.8).
- :func:`list_events` returns records **most-recent-first** (Req 6.4). To avoid a
  full table scan, the design uses a Global Secondary Index keyed by a *constant*
  partition value plus the ``timestamp`` sort key; querying that index with
  ``ScanIndexForward=False`` yields descending-by-timestamp order directly from
  DynamoDB. When no records exist the result is an empty list (Req 6.7).

The recency GSI's attribute/index names are defined here as constants so the
Terraform table definition (Task 12.2, ``data.tf``) can mirror them exactly.
The physical table name is resolved from configuration/env (Req 11.3/11.4).
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Union

from boto3.dynamodb.conditions import Key

from domain.history import HistoryEvent

from . import dynamo

__all__ = [
    "HistoryWriteError",
    "RECENCY_INDEX",
    "RECENCY_PK_ATTR",
    "RECENCY_PK_VALUE",
    "RECENCY_SK_ATTR",
    "put",
    "list_events",
]

# Logical table this repository owns.
_TABLE = "history"

# --- Recency GSI shape (mirror these in data.tf, Task 12.2) ------------------
# Name of the Global Secondary Index used for recency-ordered listing (Req 6.4).
RECENCY_INDEX = "history-recency-index"
# Constant partition-key attribute + value: every history item carries the same
# partition value so the whole table lives in one GSI partition, letting a
# single Query return every record ordered by the sort key without a scan.
RECENCY_PK_ATTR = "gsi_recency_pk"
RECENCY_PK_VALUE = "history"
# Sort-key attribute for the GSI: the ISO-8601 event timestamp. Lexicographic
# ordering of ISO-8601 timestamps matches chronological ordering.
RECENCY_SK_ATTR = "timestamp"


class HistoryWriteError(RuntimeError):
    """Raised when writing a record to the History_Table fails (Req 6.8).

    Distinct from the generic persistence error so the REST layer can return a
    response specifically indicating the *history write* failure.
    """

    def __init__(self, cause: BaseException | None = None) -> None:
        self.cause = cause
        super().__init__("history_write_failed")


def _table():
    """Return the boto3 ``Table`` for the configured ``history`` table (Req 11.4)."""
    return dynamo.get_table(_TABLE)


def _to_item(event: Union[HistoryEvent, dict[str, Any]]) -> dict[str, Any]:
    """Convert a HistoryEvent (or plain dict) into a DynamoDB item.

    Injects the constant recency partition value so the record is queryable via
    the recency GSI. ``None`` attributes (e.g. an absent ``rule_id`` for manual
    events) are dropped so DynamoDB does not store null placeholders.
    """
    if isinstance(event, HistoryEvent):
        data: dict[str, Any] = asdict(event)
    else:
        data = dict(event)
    # Drop keys whose value is None (DynamoDB has no first-class null we want).
    data = {k: v for k, v in data.items() if v is not None}
    # Stamp the constant partition value used by the recency GSI.
    data[RECENCY_PK_ATTR] = RECENCY_PK_VALUE
    return dynamo.to_dynamo(data)


def put(event: Union[HistoryEvent, dict[str, Any]]) -> None:
    """Write a history record; raise :class:`HistoryWriteError` on failure.

    The write is retried up to 3 times by :func:`dynamo.with_retry`; if it still
    fails, the resulting :class:`dynamo.PersistenceError` is translated into a
    :class:`HistoryWriteError` so callers can surface a history-write failure
    response (Req 6.8).
    """
    item = _to_item(event)
    try:
        dynamo.with_retry(
            lambda: _table().put_item(Item=item), name="history.put"
        )
    except dynamo.PersistenceError as exc:
        raise HistoryWriteError(exc) from exc


def list_events() -> list[dict[str, Any]]:
    """Return every history record ordered most-recent-first (Req 6.4).

    Queries the recency GSI on the constant partition value with
    ``ScanIndexForward=False`` (descending sort key = descending timestamp).
    Returns ``[]`` when no records exist (Req 6.7). The query is paginated to
    cover histories larger than a single page.
    """

    def _query(start_key: dict[str, Any] | None):
        kwargs: dict[str, Any] = {
            "IndexName": RECENCY_INDEX,
            "KeyConditionExpression": Key(RECENCY_PK_ATTR).eq(RECENCY_PK_VALUE),
            "ScanIndexForward": False,  # descending -> most recent first
        }
        if start_key is not None:
            kwargs["ExclusiveStartKey"] = start_key
        return _table().query(**kwargs)

    items: list[dict[str, Any]] = []
    start_key: dict[str, Any] | None = None
    while True:
        resp = dynamo.with_retry(
            lambda sk=start_key: _query(sk), name="history.list"
        )
        items.extend(resp.get("Items", []))
        start_key = resp.get("LastEvaluatedKey")
        if not start_key:
            break

    return [dynamo.from_dynamo(item) for item in items]
