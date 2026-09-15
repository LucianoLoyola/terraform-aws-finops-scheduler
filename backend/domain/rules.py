"""Task 8.1 — Schedule_Rule domain model and field validation (pure, no AWS I/O).

This module defines the in-memory :class:`Rule` model (design.md → Data Models)
and :func:`validate_rule`, the pure field validation that the rules CRUD
endpoints run before any DynamoDB write or EventBridge Scheduler provisioning.

Validation is intentionally free of AWS I/O so it is directly property-testable
(design.md → Testing Strategy). A validation failure raises
:class:`RuleValidationError`, which names the offending field and carries a safe
human-readable detail. No caller state is mutated on failure — validation only
reads the candidate rule (Req 1.10, 1.8, 1.9).

Requirements covered here:
- 1.2: supported presets (everyday, weekdays, days_of_week, days_of_month) and
  their day-subset domains (non-empty weekday subset of MON..SUN; non-empty
  day-of-month subset of 1..31).
- 1.4: action ∈ {start, stop}; time hour 0-23 / minute 0-59; IANA timezone.
- 1.5: 0..366 valid ``YYYY-MM-DD`` exception dates.
- 1.8: unrecognized IANA timezone rejected naming the ``timezone`` field.
- 1.9: custom mode requires a valid ``cron_expr``.
- 1.10: a missing required field or an out-of-range value is rejected naming the
  offending field.
- 5.1: tag selector carries 1..50 string key/value pairs.

Timezone and cron validity are delegated to :mod:`domain.schedule` so the same
reusable checks back both rule validation and schedule provisioning.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from domain import schedule

__all__ = [
    "VALID_ACTIONS",
    "SCHEDULE_TYPES",
    "PRESETS",
    "WEEKDAYS",
    "MIN_TAG_SELECTOR_PAIRS",
    "MAX_TAG_SELECTOR_PAIRS",
    "MAX_EXCEPTIONS",
    "RuleValidationError",
    "Rule",
    "validate_rule",
]

# Exactly one of these is a valid action (Req 1.4).
VALID_ACTIONS = ("start", "stop")

# A rule is scheduled either from a preset or from a custom cron expression.
SCHEDULE_TYPES = ("preset", "cron")

# Supported Rule_Preset values (Req 1.2).
PRESETS = ("everyday", "weekdays", "days_of_week", "days_of_month")

# Weekday tokens used by days_of_week and by the EventBridge cron translation.
WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

# A Tag_Selector carries 1..50 tag key/value criteria (Req 5.1).
MIN_TAG_SELECTOR_PAIRS = 1
MAX_TAG_SELECTOR_PAIRS = 50

# A rule may carry 0..366 exception dates (Req 1.5).
MAX_EXCEPTIONS = 366


class RuleValidationError(ValueError):
    """Raised when a Schedule_Rule fails field validation.

    ``field`` names the offending field (e.g. ``"timezone"``, ``"time"``) so the
    router can surface ``{"error": "validation_error", "field": <field>,
    "detail": <detail>}`` (design.md → REST API Contracts, Req 1.10). Raising
    this error never mutates any external state.
    """

    def __init__(self, field: str, detail: str) -> None:
        self.field = field
        self.detail = detail
        super().__init__(f"{field}: {detail}")


@dataclass
class Rule:
    """In-memory Schedule_Rule (design.md → Data Models).

    Mirrors the ``rules`` table item shape. ``days`` is empty unless the preset
    is ``days_of_week`` (weekday tokens) or ``days_of_month`` (integers 1..31).
    ``cron_expr`` is only meaningful when ``schedule_type == "cron"``.
    """

    rule_id: str
    name: str
    action: str
    tag_selector: dict[str, str]
    schedule_type: str
    time: str
    timezone: str
    preset: Optional[str] = None
    days: list = field(default_factory=list)
    exceptions: list[str] = field(default_factory=list)
    cron_expr: Optional[str] = None
    enabled: bool = True
    scheduler_name: str = ""


def _validate_action(action: Any) -> None:
    """action must be present and exactly one of start/stop (Req 1.4, 1.10)."""
    if action is None:
        raise RuleValidationError("action", "action is required")
    if action not in VALID_ACTIONS:
        raise RuleValidationError("action", "action must be start or stop")


def _validate_time(value: Any) -> None:
    """time must be ``HH:MM`` with hour 0-23 and minute 0-59 (Req 1.4, 1.10)."""
    if value is None:
        raise RuleValidationError("time", "time is required")
    if not isinstance(value, str):
        raise RuleValidationError("time", "time must be a string of the form HH:MM")
    parts = value.split(":")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise RuleValidationError("time", "time must be of the form HH:MM")
    hh, mm = parts
    if not (hh.isdigit() and mm.isdigit()):
        raise RuleValidationError("time", "time must be of the form HH:MM")
    hour, minute = int(hh), int(mm)
    if not (0 <= hour <= 23):
        raise RuleValidationError("time", "hour must be between 0 and 23")
    if not (0 <= minute <= 59):
        raise RuleValidationError("time", "minute must be between 0 and 59")


def _validate_timezone(value: Any) -> None:
    """timezone must be a recognized IANA identifier (Req 1.4, 1.8)."""
    if value is None:
        raise RuleValidationError("timezone", "timezone is required")
    if not isinstance(value, str) or not schedule.is_valid_timezone(value):
        raise RuleValidationError("timezone", "unrecognized IANA timezone")


def _validate_tag_selector(value: Any) -> None:
    """tag_selector must be 1..50 string key/value pairs (Req 5.1)."""
    if value is None:
        raise RuleValidationError("tag_selector", "tag_selector is required")
    if not isinstance(value, dict):
        raise RuleValidationError(
            "tag_selector", "tag_selector must be an object of tag key/value pairs"
        )
    if len(value) < MIN_TAG_SELECTOR_PAIRS:
        raise RuleValidationError(
            "tag_selector",
            f"tag_selector must contain at least {MIN_TAG_SELECTOR_PAIRS} pair",
        )
    if len(value) > MAX_TAG_SELECTOR_PAIRS:
        raise RuleValidationError(
            "tag_selector",
            f"tag_selector must contain at most {MAX_TAG_SELECTOR_PAIRS} pairs",
        )
    for key, val in value.items():
        if not isinstance(key, str) or not isinstance(val, str):
            raise RuleValidationError(
                "tag_selector", "tag_selector keys and values must be strings"
            )


def _validate_days_of_week(days: Any) -> None:
    """days must be a non-empty subset of MON..SUN (Req 1.2)."""
    if not isinstance(days, list) or len(days) == 0:
        raise RuleValidationError(
            "days", "days_of_week requires a non-empty list of weekday tokens"
        )
    for day in days:
        if day not in WEEKDAYS:
            raise RuleValidationError(
                "days",
                "days_of_week values must be weekday tokens (MON..SUN)",
            )


def _validate_days_of_month(days: Any) -> None:
    """days must be a non-empty subset of 1..31 (Req 1.2)."""
    if not isinstance(days, list) or len(days) == 0:
        raise RuleValidationError(
            "days", "days_of_month requires a non-empty list of day integers"
        )
    for day in days:
        # bool is a subclass of int; reject it explicitly so True/False are not
        # silently accepted as 1/0.
        if isinstance(day, bool) or not isinstance(day, int):
            raise RuleValidationError(
                "days", "days_of_month values must be integers between 1 and 31"
            )
        if not (1 <= day <= 31):
            raise RuleValidationError(
                "days", "days_of_month values must be integers between 1 and 31"
            )


def _validate_schedule(rule_like: dict[str, Any]) -> None:
    """Validate the recurrence definition (preset/day-subset or custom cron).

    Enforces Req 1.2 (preset domains), Req 1.3/1.9 (custom cron validity), and
    Req 1.10 (schedule_type presence/range).
    """
    schedule_type = rule_like.get("schedule_type")
    if schedule_type is None:
        raise RuleValidationError("schedule_type", "schedule_type is required")
    if schedule_type not in SCHEDULE_TYPES:
        raise RuleValidationError(
            "schedule_type", "schedule_type must be preset or cron"
        )

    if schedule_type == "cron":
        cron_expr = rule_like.get("cron_expr")
        if cron_expr is None:
            raise RuleValidationError(
                "cron_expr", "cron_expr is required when schedule_type is cron"
            )
        if not isinstance(cron_expr, str) or not schedule.is_valid_cron(cron_expr):
            raise RuleValidationError("cron_expr", "invalid cron expression")
        return

    # --- preset mode --------------------------------------------------------
    preset = rule_like.get("preset")
    if preset is None:
        raise RuleValidationError(
            "preset", "preset is required when schedule_type is preset"
        )
    if preset not in PRESETS:
        raise RuleValidationError(
            "preset",
            "preset must be one of everyday, weekdays, days_of_week, days_of_month",
        )

    days = rule_like.get("days", [])
    if preset == "days_of_week":
        _validate_days_of_week(days)
    elif preset == "days_of_month":
        _validate_days_of_month(days)


def _validate_exceptions(value: Any) -> None:
    """exceptions must be 0..366 valid ``YYYY-MM-DD`` dates (Req 1.5)."""
    if value is None:
        return
    if not isinstance(value, list):
        raise RuleValidationError("exceptions", "exceptions must be a list of dates")
    if len(value) > MAX_EXCEPTIONS:
        raise RuleValidationError(
            "exceptions", f"exceptions must contain at most {MAX_EXCEPTIONS} dates"
        )
    for entry in value:
        if not isinstance(entry, str):
            raise RuleValidationError(
                "exceptions", "each exception must be a YYYY-MM-DD date string"
            )
        try:
            date.fromisoformat(entry)
        except ValueError:
            raise RuleValidationError(
                "exceptions",
                f"exception '{entry}' is not a valid YYYY-MM-DD date",
            )


def _as_dict(rule: Any) -> dict[str, Any]:
    """Normalize a :class:`Rule` or a raw mapping into a plain dict view."""
    if isinstance(rule, Rule):
        return {
            "action": rule.action,
            "tag_selector": rule.tag_selector,
            "schedule_type": rule.schedule_type,
            "preset": rule.preset,
            "days": rule.days,
            "time": rule.time,
            "timezone": rule.timezone,
            "exceptions": rule.exceptions,
            "cron_expr": rule.cron_expr,
        }
    if isinstance(rule, dict):
        return rule
    raise RuleValidationError("rule", "rule must be a Rule or a mapping")


def validate_rule(rule: Any) -> None:
    """Validate a Schedule_Rule's fields, raising on the first offending field.

    Accepts either a :class:`Rule` instance or a raw request mapping. Runs the
    checks for action, time, timezone, tag selector, recurrence
    (preset/day-subset or custom cron), and exception dates. Reads only — never
    mutates the input or any external state (Req 1.10).

    Args:
        rule: The candidate :class:`Rule` or request body mapping.

    Raises:
        RuleValidationError: naming the first field found missing or out of
            range (Req 1.2, 1.4, 1.5, 1.8, 1.9, 1.10, 5.1).
    """
    data = _as_dict(rule)

    _validate_action(data.get("action"))
    _validate_time(data.get("time"))
    _validate_timezone(data.get("timezone"))
    _validate_tag_selector(data.get("tag_selector"))
    _validate_schedule(data)
    _validate_exceptions(data.get("exceptions"))
