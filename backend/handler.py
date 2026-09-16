"""Lambda entrypoint for the Compute_Lambda.

This module is the single entrypoint AWS Lambda invokes. Its only job is to
classify each invocation and delegate to the correct downstream seam. It holds
**no business logic** (Requirement 10) — dispatch classification only.

Invocation shapes (see design "Invocation Dispatch"):

- **HTTP_Invocation** — an API Gateway REST proxy event, identified by the
  presence of ``httpMethod`` and/or ``requestContext`` on the event. Routed to
  the REST/SPA handler in :mod:`router` (Req 10.2, 10.3, 10.4).
- **Scheduler_Invocation** — an EventBridge Scheduler event of the form
  ``{"source": "scheduler", "rule_id": ...}``. Routed to the scheduled-execution
  seam (Req 10.5).
- **unknown** — anything else. Rejected without routing, returning an error
  outcome (Req 10.6).

The downstream seams (REST routing, scheduled execution) are implemented in
later tasks; here they are thin, clearly-marked delegation points so no code is
orphaned.
"""

from __future__ import annotations

from typing import Any

import router

# Invocation classes produced by :func:`classify_invocation`.
INVOCATION_HTTP = "http"
INVOCATION_SCHEDULER = "scheduler"
INVOCATION_UNKNOWN = "unknown"

# Marker used by Scheduler_Invocation payloads (Req 2.8 / 10.5).
SCHEDULER_SOURCE = "scheduler"


def classify_invocation(event: Any) -> str:
    """Classify a raw Lambda ``event`` as HTTP, scheduler, or unknown.

    Classification is pure and side-effect free (Req 10.1):

    - HTTP when the event carries ``httpMethod`` or ``requestContext``.
    - scheduler when the payload is ``{"source": "scheduler", "rule_id": ...}``.
    - unknown otherwise.
    """
    if not isinstance(event, dict):
        return INVOCATION_UNKNOWN

    if "httpMethod" in event or "requestContext" in event:
        return INVOCATION_HTTP

    if event.get("source") == SCHEDULER_SOURCE and "rule_id" in event:
        return INVOCATION_SCHEDULER

    return INVOCATION_UNKNOWN


def handle_scheduler_invocation(event: dict, context: Any = None) -> dict:
    """Scheduled-execution seam (Req 10.5).

    Delegates to :func:`services.scheduled_executor.execute_rule`, which loads
    the referenced rule, evaluates exception dates in the rule's timezone,
    resolves instances by tag, starts/stops them, and records the outcome in the
    History_Table (Req 3.1, 3.2, 3.4, 3.7, 3.8, 3.9).
    """
    from services.scheduled_executor import execute_rule

    rule_id = event.get("rule_id")
    outcome = execute_rule(rule_id)
    return {
        "outcome": "scheduled",
        "routed": True,
        "rule_id": rule_id,
        "disposition": outcome.disposition,
        "event_id": outcome.event_id,
    }


def handle_unknown_invocation(event: Any, context: Any = None) -> dict:
    """Reject an invocation that is neither HTTP nor scheduler (Req 10.6).

    The invocation is not routed and an error outcome is returned.
    """
    return {"outcome": "error", "error": "unknown_invocation", "routed": False}


def handler(event: Any, context: Any = None) -> Any:
    """AWS Lambda entrypoint: classify then delegate.

    No business logic lives here (Req 10) — it only dispatches to the correct
    seam based on the invocation class.
    """
    invocation = classify_invocation(event)

    if invocation == INVOCATION_HTTP:
        return router.route_http(event, context)
    if invocation == INVOCATION_SCHEDULER:
        return handle_scheduler_invocation(event, context)
    return handle_unknown_invocation(event, context)


# AWS Lambda's conventional handler name.
lambda_handler = handler
