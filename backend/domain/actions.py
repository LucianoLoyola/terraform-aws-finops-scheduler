"""Task 4.5 — manual-action request parsing and validation (pure, no AWS I/O).

The manual-action endpoint (``POST /api/actions``) accepts a body of the form
``{"action": "start" | "stop", "tag_selector": {<k>: <v>, ...}}`` (design.md →
REST API Contracts). This module owns the *pure* validation of that body so the
router can reject malformed input with a ``validation_error`` before touching
any AWS service (Req 4.6).

Validation rules (Req 4.6):
- ``action`` must be present and be exactly one of ``"start"`` or ``"stop"``.
- ``tag_selector`` must be present and be a non-empty mapping of string keys to
  string values (a Tag_Selector carries 1..50 key/value pairs — Req 5.1).

A failure is reported as :class:`ManualActionValidationError` carrying a
human-readable ``detail`` that names the offending input, mirroring the contract
``{"error": "validation_error", "detail": "action must be start or stop"}``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

__all__ = [
    "VALID_ACTIONS",
    "MAX_TAG_SELECTOR_PAIRS",
    "ManualActionValidationError",
    "ManualActionRequest",
    "parse_manual_action",
]

# The only two actions a manual request may resolve to (Req 4.6).
VALID_ACTIONS = ("start", "stop")

# A Tag_Selector carries 1..50 tag key/value criteria (Req 5.1).
MAX_TAG_SELECTOR_PAIRS = 50


class ManualActionValidationError(ValueError):
    """Raised when a ``POST /api/actions`` body is invalid (Req 4.6).

    ``detail`` is a safe, human-readable message describing the unmet rule; the
    router surfaces it verbatim in the ``validation_error`` response.
    """

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(detail)


@dataclass(frozen=True)
class ManualActionRequest:
    """A validated manual-action request.

    ``action`` is guaranteed to be one of :data:`VALID_ACTIONS` and
    ``tag_selector`` a non-empty ``dict[str, str]`` of 1..50 pairs.
    """

    action: str
    tag_selector: dict[str, str]


def parse_manual_action(body: Any) -> ManualActionRequest:
    """Parse and validate a manual-action request body (Req 4.6, 5.1).

    Args:
        body: The decoded JSON request body (expected to be a mapping).

    Returns:
        A :class:`ManualActionRequest` when the body is well-formed.

    Raises:
        ManualActionValidationError: if the body is not a mapping, omits the
            action or the tag selector, provides an action other than
            ``start``/``stop``, or provides a tag selector that is not a
            non-empty mapping of string key/value pairs.
    """
    if not isinstance(body, dict):
        raise ManualActionValidationError("request body must be a JSON object")

    # --- action -------------------------------------------------------------
    if "action" not in body or body.get("action") is None:
        raise ManualActionValidationError("action is required")
    action = body["action"]
    if action not in VALID_ACTIONS:
        raise ManualActionValidationError("action must be start or stop")

    # --- tag_selector -------------------------------------------------------
    if "tag_selector" not in body or body.get("tag_selector") is None:
        raise ManualActionValidationError("tag_selector is required")
    tag_selector = body["tag_selector"]
    if not isinstance(tag_selector, dict) or len(tag_selector) == 0:
        raise ManualActionValidationError(
            "tag_selector must be a non-empty object of tag key/value pairs"
        )
    if len(tag_selector) > MAX_TAG_SELECTOR_PAIRS:
        raise ManualActionValidationError(
            f"tag_selector must contain at most {MAX_TAG_SELECTOR_PAIRS} pairs"
        )
    for key, value in tag_selector.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ManualActionValidationError(
                "tag_selector keys and values must be strings"
            )

    return ManualActionRequest(action=action, tag_selector=dict(tag_selector))
