"""Task 2.5 — CRUD repository for the ``rules`` table.

Thin persistence layer over the ``rules`` DynamoDB table (PK ``rule_id``). All
operations go through :func:`dynamo.with_retry` so a transient read/write is
retried up to 3 times before surfacing a :class:`dynamo.PersistenceError`
(Req 11.5). The physical table name is resolved from configuration/env via
:func:`dynamo.table_name` / :func:`dynamo.get_table` — never hard-coded
(Req 11.3).

This repository stores/returns plain ``dict`` items (marshalled through the
``to_dynamo`` / ``from_dynamo`` helpers). Mapping to/from the ``Rule`` domain
model is the caller's concern, keeping the repo model-agnostic.
"""

from __future__ import annotations

from typing import Any, Optional

from . import dynamo

__all__ = [
    "create",
    "get",
    "list_rules",
    "update",
    "delete",
]

# Logical table this repository owns; resolved to a physical name at call time.
_TABLE = "rules"


def _table():
    """Return the boto3 ``Table`` for the configured ``rules`` table (Req 11.3)."""
    return dynamo.get_table(_TABLE)


def create(rule: dict[str, Any]) -> dict[str, Any]:
    """Persist a new rule item and return it.

    The item must contain a ``rule_id`` partition key. The write is retried up
    to 3 times (Req 11.5); on unrecoverable failure a ``PersistenceError`` is
    raised and no partial write remains.
    """
    if "rule_id" not in rule:
        raise ValueError("rule item requires a 'rule_id'")
    item = dynamo.to_dynamo(rule)
    dynamo.with_retry(lambda: _table().put_item(Item=item), name="rules.create")
    return rule


def get(rule_id: str) -> Optional[dict[str, Any]]:
    """Return the rule with ``rule_id`` or ``None`` if it does not exist."""

    def _op():
        return _table().get_item(Key={"rule_id": rule_id})

    resp = dynamo.with_retry(_op, name="rules.get")
    item = resp.get("Item")
    return dynamo.from_dynamo(item) if item is not None else None


def list_rules() -> list[dict[str, Any]]:
    """Return all rule items.

    The ``rules`` table is expected to hold a small number of rules, so a scan
    (paginated) is acceptable here. Ordering is not significant for rules.
    """

    def _op():
        return _table().scan()

    items: list[dict[str, Any]] = []
    resp = dynamo.with_retry(_op, name="rules.list")
    items.extend(resp.get("Items", []))
    # Follow pagination if the table ever grows beyond a single page.
    while "LastEvaluatedKey" in resp:
        start_key = resp["LastEvaluatedKey"]

        def _next(sk=start_key):
            return _table().scan(ExclusiveStartKey=sk)

        resp = dynamo.with_retry(_next, name="rules.list")
        items.extend(resp.get("Items", []))
    return [dynamo.from_dynamo(item) for item in items]


def update(rule: dict[str, Any]) -> dict[str, Any]:
    """Overwrite the rule item identified by its ``rule_id`` and return it.

    Uses ``put_item`` (full replace) which is the simplest correct semantics
    for an edit that supplies the complete rule. Retried up to 3 times.
    """
    if "rule_id" not in rule:
        raise ValueError("rule item requires a 'rule_id'")
    item = dynamo.to_dynamo(rule)
    dynamo.with_retry(lambda: _table().put_item(Item=item), name="rules.update")
    return rule


def delete(rule_id: str) -> None:
    """Delete the rule with ``rule_id``.

    Idempotent: deleting a missing rule is a no-op (DynamoDB ``delete_item`` does
    not error on a missing key). Retried up to 3 times.
    """
    dynamo.with_retry(
        lambda: _table().delete_item(Key={"rule_id": rule_id}),
        name="rules.delete",
    )
