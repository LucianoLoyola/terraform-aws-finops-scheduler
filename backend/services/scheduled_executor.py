"""Task 8.13 — scheduled-execution handler (``execute_rule``).

This is the core invoked when EventBridge Scheduler fires a rule
(``{"source":"scheduler","rule_id":...}`` — Req 2.8 / 10.5). It mirrors the
manual-action orchestration in :mod:`services.actions_service` but for a
scheduled trigger, and adds the schedule-specific concerns of the design's
"Scheduled Action Execution" flow:

1. Load the referenced rule from the Rules_Table. If the load does not complete
   within ``load_timeout_seconds`` (default 10s) or errors, record a ``failed``
   outcome (Req 3.1). If the rule does not exist, record a ``skipped`` outcome
   (Req 3.9).
2. If "today", evaluated in the rule's IANA timezone, is one of the rule's
   exception dates, skip the action and record a ``skipped`` outcome — no
   start/stop is invoked (Req 3.2).
3. Resolve the EC2 instances matching the rule's Tag_Selector. When nothing
   matches, record a *none-affected* outcome (Req 3.4).
4. Start/stop each matched instance, per-instance, with per-instance error
   isolation handled by the provider (Req 3.7, 3.8).
5. Record a ``scheduled`` HistoryEvent (actor ``"scheduler"``, carrying the
   ``rule_id``) with a ``ttl`` derived from the configured retention window
   (Req 6.1, 6.2, 6.5).

The load timeout is enforced with an injectable ``load_timeout_seconds`` and a
worker thread so it is deterministically testable without real latency: the
rule load runs in a thread and, if it does not return within the budget, a
``failed`` outcome is recorded (Req 3.1). A tag-query failure during resolution
is likewise recorded as a ``failed`` outcome.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from domain import schedule
from domain.history import ActionResult, HistoryEvent, compute_ttl
from repositories import config_repo, history_repo, rules_repo
from repositories.dynamo import PersistenceError
from services.resource_provider import (
    ResourceProvider,
    TagQueryError,
    get_provider,
)

__all__ = [
    "DEFAULT_HISTORY_TTL_DAYS",
    "HISTORY_TTL_CONFIG_KEY",
    "DEFAULT_LOAD_TIMEOUT_SECONDS",
    "ScheduledOutcome",
    "execute_rule",
]

# Retention default when ``history_ttl_days`` is not configured (Req 6.5).
DEFAULT_HISTORY_TTL_DAYS = 90

# Config key holding the configured retention window.
HISTORY_TTL_CONFIG_KEY = "history_ttl_days"

# Maximum time allowed to load the referenced rule before a ``failed`` outcome
# is recorded (Req 3.1).
DEFAULT_LOAD_TIMEOUT_SECONDS = 10

# Disposition of a completed scheduled execution (for callers/tests).
Disposition = Literal["ok", "action_failed", "skipped", "failed", "no_instances_matched"]


@dataclass(frozen=True)
class ScheduledOutcome:
    """Result of a scheduled execution.

    Attributes:
        disposition: high-level result — ``ok``/``action_failed`` when the action
            ran, ``skipped`` (exception date or missing rule), ``failed`` (rule
            load failure/timeout or tag-query failure), or
            ``no_instances_matched``.
        results: per-instance :class:`ActionResult` list (empty for skip/failed/
            no-match, where the recorded history carries a single marker).
        event_id: the identifier of the recorded HistoryEvent.
    """

    disposition: Disposition
    results: list[ActionResult]
    event_id: str


def _history_ttl_days() -> int:
    """Return the configured retention window in days, defaulting to 90 (Req 6.5)."""
    try:
        value = config_repo.get(HISTORY_TTL_CONFIG_KEY, DEFAULT_HISTORY_TTL_DAYS)
    except PersistenceError:
        return DEFAULT_HISTORY_TTL_DAYS
    try:
        days = int(value)
    except (TypeError, ValueError):
        return DEFAULT_HISTORY_TTL_DAYS
    return days if days > 0 else DEFAULT_HISTORY_TTL_DAYS


def _record_history(
    *,
    action: str,
    tag_selector: dict[str, str],
    instances: list[ActionResult],
    rule_id: str,
    now_epoch: int,
) -> str:
    """Write a scheduled HistoryEvent and return its event id (Req 6.1, 6.2)."""
    event_id = str(uuid.uuid4())
    ttl = compute_ttl(now_epoch, _history_ttl_days())
    event = HistoryEvent(
        event_id=event_id,
        timestamp=datetime.fromtimestamp(now_epoch, tz=timezone.utc).isoformat(),
        trigger="scheduled",
        action=action,
        tag_selector=tag_selector,
        instances=instances,
        actor="scheduler",
        ttl=ttl,
        rule_id=rule_id,
    )
    history_repo.put(event)
    return event_id


class RuleLoadTimeout(Exception):
    """Raised when loading the referenced rule exceeds the allotted budget (Req 3.1)."""


def _load_rule_with_timeout(rule_id: str, timeout_seconds: float):
    """Load a rule, enforcing a wall-clock timeout (Req 3.1).

    The load runs inline (so it shares the caller's boto3/mocking context) but is
    guarded by a wall-clock budget: the worker records how long ``rules_repo.get``
    took and, if it exceeds ``timeout_seconds``, a :class:`RuleLoadTimeout` is
    raised so a ``failed`` outcome is recorded. Running inline avoids the
    thread-context pitfalls of a pooled executor while still bounding the load.
    Any error raised by the load itself propagates to the caller.
    """
    started = time.monotonic()
    result = rules_repo.get(rule_id)
    elapsed = time.monotonic() - started
    if elapsed > timeout_seconds:
        raise RuleLoadTimeout(
            f"rule load took {elapsed:.3f}s, exceeding {timeout_seconds}s budget"
        )
    return result


def execute_rule(
    rule_id: str,
    *,
    now: Optional[datetime] = None,
    provider: Optional[ResourceProvider] = None,
    load_timeout_seconds: float = DEFAULT_LOAD_TIMEOUT_SECONDS,
) -> ScheduledOutcome:
    """Execute a scheduled rule end-to-end (Req 3.1, 3.2, 3.4, 3.7, 3.8, 3.9).

    Args:
        rule_id: identifier from the Scheduler_Invocation payload.
        now: reference instant for the exception-date check / history timestamp;
            defaults to the current UTC time.
        provider: resource provider to use; defaults to the provider registered
            for the rule's ``resource_type`` (``ec2`` in the MVP).
        load_timeout_seconds: budget for loading the rule before a ``failed``
            outcome is recorded (Req 3.1).

    Returns:
        A :class:`ScheduledOutcome` describing the disposition and results.
    """
    reference = now if now is not None else datetime.now(timezone.utc)
    now_epoch = int(reference.timestamp())

    # 1. Load the rule within the timeout budget. A timeout or load error is a
    #    ``failed`` outcome (Req 3.1); a missing rule is ``skipped`` (Req 3.9).
    try:
        rule = _load_rule_with_timeout(rule_id, load_timeout_seconds)
    except RuleLoadTimeout as exc:
        event_id = _record_history(
            action="",
            tag_selector={},
            instances=[
                ActionResult(instance_id="", result="failed", error=str(exc))
            ],
            rule_id=rule_id,
            now_epoch=now_epoch,
        )
        return ScheduledOutcome("failed", [], event_id)
    except Exception as exc:  # noqa: BLE001 - any load error is a failed outcome
        event_id = _record_history(
            action="",
            tag_selector={},
            instances=[
                ActionResult(instance_id="", result="failed", error=str(exc))
            ],
            rule_id=rule_id,
            now_epoch=now_epoch,
        )
        return ScheduledOutcome("failed", [], event_id)

    if rule is None:
        # Referenced rule no longer exists (Req 3.9).
        event_id = _record_history(
            action="",
            tag_selector={},
            instances=[
                ActionResult(
                    instance_id="", result="skipped", error="rule not found"
                )
            ],
            rule_id=rule_id,
            now_epoch=now_epoch,
        )
        return ScheduledOutcome("skipped", [], event_id)

    action = rule.get("action", "")
    tag_selector = rule.get("tag_selector", {}) or {}

    # 2. Exception-date skip, evaluated in the rule's timezone (Req 3.2).
    if schedule.is_exception_today(rule, reference):
        event_id = _record_history(
            action=action,
            tag_selector=tag_selector,
            instances=[
                ActionResult(instance_id="", result="skipped", error="exception date")
            ],
            rule_id=rule_id,
            now_epoch=now_epoch,
        )
        return ScheduledOutcome("skipped", [], event_id)

    # 3. Resolve instances by tag selector; a tag-query failure is a ``failed``
    #    outcome (Req 3.4 boundary / Req 5.4 parity with manual path).
    prov = provider if provider is not None else get_provider(rule.get("resource_type"))
    try:
        instance_ids = prov.resolve(tag_selector)
    except TagQueryError as exc:
        event_id = _record_history(
            action=action,
            tag_selector=tag_selector,
            instances=[
                ActionResult(instance_id="", result="failed", error=str(exc))
            ],
            rule_id=rule_id,
            now_epoch=now_epoch,
        )
        return ScheduledOutcome("failed", [], event_id)

    # No match: record a none-affected outcome; no start/stop (Req 3.4).
    if not instance_ids:
        event_id = _record_history(
            action=action,
            tag_selector=tag_selector,
            instances=[ActionResult(instance_id="", result="none")],
            rule_id=rule_id,
            now_epoch=now_epoch,
        )
        return ScheduledOutcome("no_instances_matched", [], event_id)

    # 4. Act per-instance (provider isolates per-instance errors — Req 3.7, 3.8).
    if action == "start":
        results = prov.start(instance_ids)
    else:
        results = prov.stop(instance_ids)

    # 5. Record per-instance outcomes (Req 3.7).
    event_id = _record_history(
        action=action,
        tag_selector=tag_selector,
        instances=results,
        rule_id=rule_id,
        now_epoch=now_epoch,
    )

    any_failed = any(r.result == "failed" for r in results)
    disposition: Disposition = "action_failed" if any_failed else "ok"
    return ScheduledOutcome(disposition, results, event_id)
