"""Task 4.5 — manual-action orchestration (resolve → act → record history).

This service is the reusable core behind ``POST /api/actions`` (design.md →
REST API Contracts / "POST /api/actions (manual)"). Given a validated
:class:`~domain.actions.ManualActionRequest`, an actor, and a resource provider,
it:

1. Resolves the EC2 instances matching the Tag_Selector via the provider
   (AND semantics — Req 5.2). A tag-query failure surfaces as
   :class:`~services.resource_provider.TagQueryError`; the caller records a
   ``failed`` outcome and returns an error response (Req 5.4).
2. When no instances match, records a *none-affected* outcome (a single
   ``ActionResult`` with ``result="none"``) and reports the no-match disposition
   (Req 4.4, 5.3).
3. Otherwise starts/stops each matched instance, obtaining one
   :class:`~domain.history.ActionResult` per instance with per-instance error
   isolation handled by the provider (Req 3.8, 4.5), and records the
   per-instance outcomes (Req 4.3).

In every non-validation case a :class:`~domain.history.HistoryEvent` is written
to the History_Table with a ``ttl`` derived from :func:`domain.history.compute_ttl`
(Req 6.1, 6.2); the retention window is read from the ``config`` table with a
default of 90 days (Req 6.5). A history write failure surfaces as
:class:`~repositories.history_repo.HistoryWriteError` (Req 6.8).

The return value is a :class:`ManualActionOutcome` describing the disposition so
the router can shape the HTTP response (200 ok / 200 no-match / 502 action
failed) without re-deriving it.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal, Optional

from domain.actions import ManualActionRequest
from domain.history import ActionResult, HistoryEvent, compute_ttl
from repositories import config_repo, history_repo
from repositories.dynamo import PersistenceError
from services.resource_provider import (
    ResourceProvider,
    TagQueryError,
    default_provider,
)

__all__ = [
    "DEFAULT_HISTORY_TTL_DAYS",
    "HISTORY_TTL_CONFIG_KEY",
    "ManualActionOutcome",
    "execute_manual_action",
]

# Retention default when ``history_ttl_days`` is not configured (Req 6.5).
DEFAULT_HISTORY_TTL_DAYS = 90

# Config key holding the configured retention window.
HISTORY_TTL_CONFIG_KEY = "history_ttl_days"

# Disposition of a completed manual action, used by the router to pick a status.
Disposition = Literal["ok", "no_instances_matched", "action_failed"]


@dataclass(frozen=True)
class ManualActionOutcome:
    """Result of orchestrating a manual action.

    Attributes:
        disposition: ``"ok"`` when every instance succeeded, ``"action_failed"``
            when at least one instance failed (Req 4.5), or
            ``"no_instances_matched"`` when the selector matched nothing (Req 4.4).
        results: The per-instance :class:`ActionResult` list. For a no-match this
            is empty (the recorded history carries a single ``none`` marker).
        event_id: The identifier of the recorded HistoryEvent.
    """

    disposition: Disposition
    results: list[ActionResult]
    event_id: str


def _history_ttl_days() -> int:
    """Return the configured retention window in days, defaulting to 90.

    The value is read from the ``config`` table (Req 6.5). If the config lookup
    is unavailable or the stored value is not a positive integer, the default of
    90 days is used so history recording is never blocked by a missing/failed
    config read.
    """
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
    actor: str,
    now_epoch: int,
) -> str:
    """Write a manual HistoryEvent and return its event id (Req 6.1, 6.2)."""
    event_id = str(uuid.uuid4())
    ttl = compute_ttl(now_epoch, _history_ttl_days())
    event = HistoryEvent(
        event_id=event_id,
        timestamp=datetime.fromtimestamp(now_epoch, tz=timezone.utc).isoformat(),
        trigger="manual",
        action=action,
        tag_selector=tag_selector,
        instances=instances,
        actor=actor,
        ttl=ttl,
    )
    history_repo.put(event)
    return event_id


def execute_manual_action(
    request: ManualActionRequest,
    *,
    actor: str,
    provider: Optional[ResourceProvider] = None,
    now_epoch: Optional[int] = None,
) -> ManualActionOutcome:
    """Resolve, act, and record history for a validated manual action.

    Args:
        request: The validated manual-action request (action + tag selector).
        actor: The authenticated principal recorded on the history event.
        provider: Resource provider to use; defaults to the EC2 provider.
        now_epoch: Override for the current epoch (seconds); defaults to now.

    Returns:
        A :class:`ManualActionOutcome` describing the disposition and results.

    Raises:
        services.resource_provider.TagQueryError: re-raised after a failed
            outcome is recorded in the History_Table, so the caller returns an
            error response (Req 5.4).
        repositories.history_repo.HistoryWriteError: if recording history fails
            (Req 6.8).
    """
    prov = provider if provider is not None else default_provider()
    now = int(time.time()) if now_epoch is None else int(now_epoch)

    # 1. Resolve by tag selector. A tag-query failure records a *failed* outcome
    #    in the History_Table (Req 5.4) before the error is re-raised so the
    #    router can return an error response.
    try:
        instance_ids = prov.resolve(request.tag_selector)
    except TagQueryError as exc:
        failed_marker = [
            ActionResult(instance_id="", result="failed", error=str(exc))
        ]
        _record_history(
            action=request.action,
            tag_selector=request.tag_selector,
            instances=failed_marker,
            actor=actor,
            now_epoch=now,
        )
        raise

    # 2. No-match: record a none-affected outcome (Req 4.4, 5.3). Neither start
    #    nor stop is invoked.
    if not instance_ids:
        none_marker = [ActionResult(instance_id="", result="none")]
        event_id = _record_history(
            action=request.action,
            tag_selector=request.tag_selector,
            instances=none_marker,
            actor=actor,
            now_epoch=now,
        )
        return ManualActionOutcome(
            disposition="no_instances_matched", results=[], event_id=event_id
        )

    # 3. Act per-instance (provider isolates per-instance errors — Req 3.8, 4.5).
    if request.action == "start":
        results = prov.start(instance_ids)
    else:
        results = prov.stop(instance_ids)

    # Record per-instance outcomes (Req 4.3).
    event_id = _record_history(
        action=request.action,
        tag_selector=request.tag_selector,
        instances=results,
        actor=actor,
        now_epoch=now,
    )

    # Any failed instance -> action_failed disposition (Req 4.5).
    any_failed = any(r.result == "failed" for r in results)
    disposition: Disposition = "action_failed" if any_failed else "ok"
    return ManualActionOutcome(
        disposition=disposition, results=results, event_id=event_id
    )
