"""Task 2.1 — history domain models and TTL computation (pure, no AWS I/O).

This module defines the shared ``ActionResult`` dataclass used by the services
to capture per-instance start/stop outcomes, the ``HistoryEvent`` model that is
persisted to the History_Table, and the pure ``compute_ttl`` helper that derives
the DynamoDB TTL epoch from a record's creation time and the configured
retention window.

Requirements:
- 6.1: an action outcome record includes a ``ttl`` attribute.
- 6.2: ``ttl`` == creation epoch (seconds) + ``history_ttl_days`` × 86400.

See design.md → Data Models for the model shapes; ``ActionResult`` lives here as
the shared result type referenced by the ``ResourceProvider`` abstraction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

# Number of seconds in a day, used for the TTL epoch computation (Req 6.2).
SECONDS_PER_DAY = 86400


@dataclass
class ActionResult:
    """Outcome of a start/stop action against a single EC2 instance.

    Shared by the resource providers and services. ``result`` captures the
    per-instance disposition; ``error`` carries the failure detail when
    ``result`` is ``"failed"`` (Req 3.8, 4.5, 5.4).
    """

    instance_id: str
    result: Literal["started", "stopped", "failed", "skipped", "none"]
    error: Optional[str] = None


@dataclass
class HistoryEvent:
    """A single action-execution record persisted to the History_Table.

    ``ttl`` is an epoch-seconds timestamp after which DynamoDB TTL expires the
    record (Req 6.1, 6.2). ``rule_id`` is present only for scheduled events.
    """

    event_id: str
    timestamp: str
    trigger: Literal["manual", "scheduled"]
    action: Literal["start", "stop"]
    tag_selector: dict[str, str]
    instances: list[ActionResult]
    actor: str
    ttl: int
    rule_id: Optional[str] = None


def compute_ttl(created_at_epoch: int, history_ttl_days: int) -> int:
    """Return the TTL epoch (seconds) for a history record.

    The TTL is the record creation time plus the retention window expressed in
    seconds: ``created_at_epoch + history_ttl_days * 86400`` (Req 6.2).

    Args:
        created_at_epoch: Record creation time as an epoch timestamp in seconds.
        history_ttl_days: Retention window in days (expected 1–365 per Req 6.5).

    Returns:
        The epoch-seconds timestamp at which the record should expire.
    """

    return created_at_epoch + history_ttl_days * SECONDS_PER_DAY
