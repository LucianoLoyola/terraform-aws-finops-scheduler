"""Task 8.1 — scheduling domain logic (pure, no AWS I/O).

This module owns the pure scheduling logic that backs both rule validation and
EventBridge Scheduler provisioning (design.md → Scheduling Design):

- :func:`is_valid_timezone` — reusable IANA timezone gate (Req 1.8, 2.4).
- :func:`is_valid_cron` — structural + field-range validation for a custom
  EventBridge Scheduler cron expression (Req 1.3, 1.9).
- :func:`preset_to_cron` — translate a preset rule into an EventBridge Scheduler
  ``cron(...)`` expression (Req 1.11, 2.3).
- :func:`is_exception_today` — decide whether "today", evaluated in the rule's
  timezone, falls on one of the rule's exception dates (Req 3.2).

EventBridge Scheduler cron format is six fields:
``cron(minute hour day-of-month month day-of-week year)`` with exactly one of
day-of-month / day-of-week set to ``?`` (design.md → Preset → Cron Translation).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo, available_timezones

__all__ = [
    "WEEKDAYS",
    "is_valid_timezone",
    "is_valid_cron",
    "preset_to_cron",
    "is_exception_today",
]

# Weekday tokens accepted by EventBridge Scheduler cron day-of-week fields.
WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

# Cached set of valid IANA timezone identifiers (from the tzdata package /
# system zoneinfo). Computed once; membership is the timezone validity gate.
_AVAILABLE_TIMEZONES = available_timezones()

# Month name tokens accepted in an EventBridge Scheduler month field.
_MONTHS = (
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
    "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",
)


def is_valid_timezone(tz: Any) -> bool:
    """Return True iff ``tz`` is a recognized IANA timezone identifier.

    Backs both rule create/edit validation (Req 1.8) and schedule provisioning
    (Req 2.4). Uses the zoneinfo database; falls back to attempting to construct
    a :class:`ZoneInfo` so identifiers present on the system but not enumerated
    are still accepted.
    """
    if not isinstance(tz, str) or not tz:
        return False
    if tz in _AVAILABLE_TIMEZONES:
        return True
    try:
        ZoneInfo(tz)
        return True
    except Exception:
        return False


def _valid_minute(field: str) -> bool:
    return _valid_numeric_field(field, 0, 59)


def _valid_hour(field: str) -> bool:
    return _valid_numeric_field(field, 0, 23)


def _valid_numeric_field(field: str, low: int, high: int) -> bool:
    """Validate a numeric cron field supporting ``*``, lists, ranges, steps."""
    if field == "*":
        return True
    for part in field.split(","):
        if not part:
            return False
        # step syntax: base/step
        base = part
        if "/" in part:
            base, _, step = part.partition("/")
            if not step.isdigit() or int(step) < 1:
                return False
            if base == "*":
                continue
        if "-" in base:
            lo, _, hi = base.partition("-")
            if not (lo.isdigit() and hi.isdigit()):
                return False
            lo_i, hi_i = int(lo), int(hi)
            if not (low <= lo_i <= high and low <= hi_i <= high and lo_i <= hi_i):
                return False
        else:
            if not base.isdigit():
                return False
            if not (low <= int(base) <= high):
                return False
    return True


def _valid_dom(field: str) -> bool:
    """Day-of-month: ``?``/``*`` or 1..31 (lists/ranges/steps allowed)."""
    if field in ("?", "*"):
        return True
    return _valid_numeric_field(field, 1, 31)


def _valid_month(field: str) -> bool:
    """Month: ``*`` or 1..12 or JAN..DEC tokens (lists/ranges allowed)."""
    if field == "*":
        return True
    upper = field.upper()
    # Allow month-name tokens (possibly in lists/ranges).
    if any(m in upper for m in _MONTHS):
        for part in upper.replace("-", ",").split(","):
            if part and part not in _MONTHS and not part.isdigit():
                return False
        return True
    return _valid_numeric_field(field, 1, 12)


def _valid_dow(field: str) -> bool:
    """Day-of-week: ``?``/``*`` or 1..7 or MON..SUN tokens (lists/ranges)."""
    if field in ("?", "*"):
        return True
    upper = field.upper()
    if any(d in upper for d in WEEKDAYS):
        for part in upper.replace("-", ",").split(","):
            if part and part not in WEEKDAYS and not part.isdigit():
                return False
        return True
    return _valid_numeric_field(field, 1, 7)


def _valid_year(field: str) -> bool:
    """Year: ``*`` or 1970..2199 (lists/ranges/steps allowed)."""
    if field == "*":
        return True
    return _valid_numeric_field(field, 1970, 2199)


def is_valid_cron(expr: Any) -> bool:
    """Return True iff ``expr`` is a valid EventBridge Scheduler cron expression.

    Validates the ``cron(min hour dom month dow year)`` structure and each
    field's range, and enforces that exactly one of day-of-month / day-of-week
    is ``?`` (EventBridge Scheduler rule). Backs the custom-cron validity gate
    (Req 1.3, 1.9). Pure and side-effect free.
    """
    if not isinstance(expr, str):
        return False
    text = expr.strip()
    if not (text.startswith("cron(") and text.endswith(")")):
        return False
    inner = text[len("cron("):-1].strip()
    fields = inner.split()
    if len(fields) != 6:
        return False
    minute, hour, dom, month, dow, year = fields

    # Exactly one of DOM / DOW must be '?' (mutually-exclusive rule).
    if (dom == "?") == (dow == "?"):
        return False

    return (
        _valid_minute(minute)
        and _valid_hour(hour)
        and _valid_dom(dom)
        and _valid_month(month)
        and _valid_dow(dow)
        and _valid_year(year)
    )


def _split_time(time_str: str) -> tuple[int, int]:
    """Split an ``HH:MM`` string into ``(hour, minute)`` integers."""
    hh, _, mm = time_str.partition(":")
    return int(hh), int(mm)


def preset_to_cron(rule: Any) -> str:
    """Translate a preset :class:`~domain.rules.Rule` into a Scheduler cron.

    Produces ``cron(minute hour day-of-month month day-of-week year)`` with
    exactly one of day-of-month / day-of-week set to ``?`` (design.md → Preset →
    Cron Translation, Req 1.11, 2.3):

    - everyday        → ``cron(<m> <h> * * ? *)``
    - weekdays        → ``cron(<m> <h> ? * MON-FRI *)``
    - days_of_week    → ``cron(<m> <h> ? * <D,D,...> *)``
    - days_of_month   → ``cron(<m> <h> <n,n,...> * ? *)``

    Args:
        rule: A rule with ``schedule_type == "preset"``, an ``HH:MM`` ``time``,
            a supported ``preset``, and (for the day presets) ``days``.

    Returns:
        The EventBridge Scheduler ``cron(...)`` expression string.

    Raises:
        ValueError: if the rule is not in preset mode or the preset is unknown.
    """
    schedule_type = _attr(rule, "schedule_type")
    if schedule_type != "preset":
        raise ValueError("preset_to_cron requires a preset-mode rule")

    time_str = _attr(rule, "time")
    hour, minute = _split_time(time_str)
    preset = _attr(rule, "preset")

    if preset == "everyday":
        return f"cron({minute} {hour} * * ? *)"

    if preset == "weekdays":
        return f"cron({minute} {hour} ? * MON-FRI *)"

    if preset == "days_of_week":
        days = list(_attr(rule, "days") or [])
        # Enumerate exactly the configured weekday tokens, canonically ordered.
        ordered = [d for d in WEEKDAYS if d in set(days)]
        dow = ",".join(ordered)
        return f"cron({minute} {hour} ? * {dow} *)"

    if preset == "days_of_month":
        days = list(_attr(rule, "days") or [])
        # Enumerate exactly the configured month-day values, ascending.
        ordered = sorted(set(days))
        dom = ",".join(str(d) for d in ordered)
        return f"cron({minute} {hour} {dom} * ? *)"

    raise ValueError(f"unsupported preset: {preset!r}")


def is_exception_today(rule: Any, now: Optional[datetime] = None) -> bool:
    """Return True iff the current date, in the rule's timezone, is an exception.

    The "current date" is computed in the rule's IANA timezone (Req 3.2). If
    ``now`` is provided it is used as the reference instant (converted into the
    rule timezone); otherwise the current time is used.

    Args:
        rule: A rule carrying ``timezone`` (IANA) and ``exceptions`` (list of
            ``YYYY-MM-DD`` strings).
        now: Optional reference instant (aware or naive). Naive values are
            interpreted as being in the rule timezone.

    Returns:
        True if today's ``YYYY-MM-DD`` in the rule timezone is in the rule's
        exception list, else False.
    """
    tz_name = _attr(rule, "timezone")
    tz = ZoneInfo(tz_name)

    if now is None:
        reference = datetime.now(tz)
    elif now.tzinfo is None:
        reference = now.replace(tzinfo=tz)
    else:
        reference = now.astimezone(tz)

    today = reference.date().isoformat()
    exceptions = _attr(rule, "exceptions") or []
    return today in set(exceptions)


def _attr(rule: Any, name: str) -> Any:
    """Read ``name`` from a dataclass-like object or a mapping."""
    if isinstance(rule, dict):
        return rule.get(name)
    return getattr(rule, name)
