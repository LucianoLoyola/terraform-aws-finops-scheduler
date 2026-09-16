"""Task 8.7 — EventBridge Scheduler CRUD (one schedule per rule).

This service owns all EventBridge Scheduler I/O for the services layer. It keeps
each :class:`~domain.rules.Rule` backed by **exactly one** schedule (design.md →
"One Schedule Per Rule", Req 2.1), named deterministically ``finops-<rule_id>``
and stored back on the rule as ``scheduler_name``.

Responsibilities (Req 2.1, 2.2, 2.3, 2.5, 2.6, 2.7, 2.8):

- :func:`create_schedule` — provision the single schedule for a rule. Exposed so
  the rules-CRUD caller (Task 8.11) can **provision before persisting** the
  rule: if provisioning fails a :class:`ScheduleProvisioningError` is raised and
  the caller never persists the rule as active (Req 2.2). On success the rule's
  ``scheduler_name`` is set and the rule is returned.
- :func:`update_schedule` — converge the existing schedule so its cron
  expression and IANA timezone match the edited rule (Req 2.5).
- :func:`delete_schedule` — delete the schedule for a rule (or by name). A
  missing schedule is swallowed so deletion is **idempotent** (Req 2.7).

Each schedule is configured with:

- the rule's cron expression — :func:`domain.schedule.preset_to_cron` for a
  preset rule, or the verbatim ``cron_expr`` for a custom rule (Req 2.3);
- ``ScheduleExpressionTimezone`` set to the rule's IANA timezone (Req 2.3), so
  triggers fire at local wall-clock time with no timezone math in our code;
- a target of the Compute_Lambda with a fixed JSON input
  ``{"source":"scheduler","rule_id":<rule_id>}`` (Req 2.8).

The boto3 ``scheduler`` client is lazily created and process-cached with a
``reset_client`` hook, mirroring the ``dynamo`` / ``ec2_service`` modules so
tests can install a moto/mocked backend after import.

Requirements: 2.1, 2.2, 2.3, 2.5, 2.6, 2.7, 2.8.
"""

from __future__ import annotations

import json
import os
from typing import Any, Optional, Union

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from domain import schedule
from domain.rules import Rule

__all__ = [
    "SCHEDULE_NAME_PREFIX",
    "ScheduleProvisioningError",
    "get_scheduler_client",
    "reset_client",
    "schedule_name_for",
    "target_input_for",
    "create_schedule",
    "update_schedule",
    "delete_schedule",
]

# Deterministic schedule-name prefix: ``finops-<rule_id>`` (design.md).
SCHEDULE_NAME_PREFIX = "finops-"

# Environment variables injected by Terraform (compute.tf / scheduler.tf):
# the target Lambda ARN, the invocation role ARN, and the optional group name.
TARGET_LAMBDA_ARN_ENV = "SCHEDULER_TARGET_LAMBDA_ARN"
SCHEDULER_ROLE_ARN_ENV = "SCHEDULER_ROLE_ARN"
SCHEDULER_GROUP_NAME_ENV = "SCHEDULER_GROUP_NAME"

# boto3 errors we surface as a provisioning failure (create/update paths).
_SCHEDULER_ERRORS = (ClientError, BotoCoreError)


class ScheduleProvisioningError(RuntimeError):
    """Raised when provisioning (create/update) an EventBridge schedule fails.

    Surfaced to the rules-CRUD caller so that, on create, the rule is **not**
    persisted as active and an error response is returned (Req 2.2). Carries the
    schedule name and the underlying error for diagnostics; the message is
    generic so it can be surfaced without leaking internal detail at the REST
    boundary.
    """

    def __init__(
        self,
        schedule_name: str,
        operation: str,
        cause: Optional[BaseException] = None,
    ) -> None:
        self.schedule_name = schedule_name
        self.operation = operation
        self.cause = cause
        super().__init__(
            f"schedule_provisioning_failed: operation={operation!r} "
            f"schedule={schedule_name!r}"
        )


# --- boto3 handle (lazily created, cached per process) ----------------------

_client = None


def get_scheduler_client():
    """Return a cached boto3 EventBridge Scheduler *client* handle."""
    global _client
    if _client is None:
        _client = boto3.client("scheduler")
    return _client


def reset_client() -> None:
    """Clear the cached scheduler client so a mocked/moto backend can install."""
    global _client
    _client = None


# --- pure helpers -----------------------------------------------------------


def schedule_name_for(rule_or_id: Union[Rule, str]) -> str:
    """Return the deterministic schedule name ``finops-<rule_id>`` for a rule.

    Accepts a :class:`Rule`, a raw mapping, or a bare ``rule_id`` string. A name
    that already carries the prefix is returned unchanged so callers may pass a
    stored ``scheduler_name`` directly.
    """
    rule_id = _rule_id_of(rule_or_id)
    if rule_id.startswith(SCHEDULE_NAME_PREFIX):
        return rule_id
    return f"{SCHEDULE_NAME_PREFIX}{rule_id}"


def target_input_for(rule_or_id: Union[Rule, str]) -> str:
    """Return the fixed target input JSON for a rule (Req 2.8).

    ``{"source":"scheduler","rule_id":<rule_id>}`` serialized compactly.
    """
    rule_id = _rule_id_of(rule_or_id)
    return json.dumps(
        {"source": "scheduler", "rule_id": rule_id}, separators=(",", ":")
    )


def _cron_for(rule: Union[Rule, dict]) -> str:
    """Return the cron expression backing a rule (Req 2.3).

    Preset rules are translated via :func:`domain.schedule.preset_to_cron`;
    custom rules pass their validated ``cron_expr`` through verbatim.
    """
    schedule_type = _attr(rule, "schedule_type")
    if schedule_type == "cron":
        cron_expr = _attr(rule, "cron_expr")
        return str(cron_expr)
    return schedule.preset_to_cron(rule)


def _timezone_of(rule: Union[Rule, dict]) -> str:
    return str(_attr(rule, "timezone"))


def _rule_id_of(rule_or_id: Any) -> str:
    if isinstance(rule_or_id, str):
        return rule_or_id
    return str(_attr(rule_or_id, "rule_id"))


def _attr(obj: Any, name: str) -> Any:
    """Read ``name`` from a dataclass-like object or a mapping."""
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name)


# --- request assembly -------------------------------------------------------


def _target(rule: Union[Rule, dict]) -> dict[str, Any]:
    """Build the schedule Target: the Compute_Lambda with the fixed input."""
    target: dict[str, Any] = {
        "Arn": os.environ.get(TARGET_LAMBDA_ARN_ENV, ""),
        "Input": target_input_for(rule),
    }
    role_arn = os.environ.get(SCHEDULER_ROLE_ARN_ENV, "")
    if role_arn:
        target["RoleArn"] = role_arn
    return target


def _schedule_params(rule: Union[Rule, dict], name: str) -> dict[str, Any]:
    """Assemble the create/update parameters shared by both operations."""
    params: dict[str, Any] = {
        "Name": name,
        "ScheduleExpression": _cron_for(rule),
        "ScheduleExpressionTimezone": _timezone_of(rule),
        "FlexibleTimeWindow": {"Mode": "OFF"},
        "Target": _target(rule),
    }
    group = os.environ.get(SCHEDULER_GROUP_NAME_ENV)
    if group:
        params["GroupName"] = group
    return params


def _group_kwargs() -> dict[str, str]:
    """Return the ``GroupName`` kwarg when a group is configured, else empty."""
    group = os.environ.get(SCHEDULER_GROUP_NAME_ENV)
    return {"GroupName": group} if group else {}


# --- CRUD -------------------------------------------------------------------


def create_schedule(rule: Union[Rule, dict]) -> Union[Rule, dict]:
    """Provision the single EventBridge schedule for ``rule`` (Req 2.1, 2.3, 2.8).

    Provision-before-persist: callers invoke this **before** persisting the rule
    so that a provisioning failure prevents an active rule from being stored
    (Req 2.2). The rule's ``scheduler_name`` is set to the deterministic name and
    the (mutated) rule is returned so the caller can persist it.

    Raises:
        ScheduleProvisioningError: if the create call fails (Req 2.2). The rule
            is left with ``scheduler_name`` set to the intended name but the
            caller must not persist it as active.
    """
    name = schedule_name_for(rule)
    _set_scheduler_name(rule, name)
    params = _schedule_params(rule, name)
    try:
        get_scheduler_client().create_schedule(**params)
    except _SCHEDULER_ERRORS as exc:
        raise ScheduleProvisioningError(name, "create", exc) from exc
    return rule


def update_schedule(rule: Union[Rule, dict]) -> Union[Rule, dict]:
    """Converge the schedule so it matches the edited ``rule`` (Req 2.5).

    Updates the cron expression, IANA timezone, and target so they reflect the
    edited rule. The update is synchronous, well within the 60-second
    convergence bound. Ensures ``scheduler_name`` is set on the returned rule.

    Raises:
        ScheduleProvisioningError: if the update call fails.
    """
    name = schedule_name_for(rule)
    _set_scheduler_name(rule, name)
    params = _schedule_params(rule, name)
    try:
        get_scheduler_client().update_schedule(**params)
    except _SCHEDULER_ERRORS as exc:
        raise ScheduleProvisioningError(name, "update", exc) from exc
    return rule


def delete_schedule(rule_or_name: Union[Rule, str, dict]) -> None:
    """Delete the schedule for a rule (Req 2.6); idempotent on a missing one.

    Accepts a :class:`Rule`, a raw mapping, a bare ``rule_id``, or an explicit
    ``finops-<id>`` schedule name. If no such schedule exists, the underlying
    ``ResourceNotFoundException`` is swallowed so deletion completes without an
    error (Req 2.7). Other errors propagate.
    """
    name = schedule_name_for(rule_or_name)
    try:
        get_scheduler_client().delete_schedule(Name=name, **_group_kwargs())
    except ClientError as exc:
        if _is_not_found(exc):
            return
        raise


def _set_scheduler_name(rule: Any, name: str) -> None:
    """Record the backing schedule name on the rule when it is mutable."""
    if isinstance(rule, dict):
        rule["scheduler_name"] = name
    elif hasattr(rule, "scheduler_name"):
        rule.scheduler_name = name


def _is_not_found(exc: ClientError) -> bool:
    """Return True iff ``exc`` is a ResourceNotFoundException (idempotency)."""
    error = getattr(exc, "response", {}).get("Error", {})
    return error.get("Code") == "ResourceNotFoundException"
