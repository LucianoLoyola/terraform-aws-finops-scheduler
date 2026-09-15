"""REST API router, SPA fallback, and auth-middleware seam.

``router.py`` sits directly below ``handler.py`` in the layered architecture
(``handler -> router -> {domain, services} -> repositories``). It owns:

- the REST route table (Req 10.2),
- the SPA static/fallback seam (Req 10.3, 10.4),
- the auth-middleware seam (Req 7.5), and
- error masking of unhandled REST errors (Req 10.7).

Task 1 establishes only the skeleton: a route table with ``GET /api/health``
returning 200, and a **pass-through** auth middleware. Every other route and
the domain/service wiring behind them are implemented in later tasks; they are
present here as clearly-marked seams so no code is orphaned.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Optional

from auth import secrets
from auth.jwt import (
    DEFAULT_LIFETIME_SECONDS,
    InvalidTokenError,
    issue_token,
    validate_token,
)
from domain.actions import ManualActionValidationError, parse_manual_action
from repositories import config_repo
from repositories.history_repo import HistoryWriteError
from services.actions_service import execute_manual_action
from services.resource_provider import TagQueryError

# Actor recorded on manual actions when no authenticated context is available.
# The full auth context is wired in Task 6; until then the router reads the
# actor from the request context via ``_actor_from_event`` with this default so
# manual actions are not blocked (Req 4.1/4.3 need an actor for the history).
DEFAULT_ACTOR = "operator"

# Routes that never require authentication (Req 7.5). Task 1 only serves
# ``GET /api/health``; ``POST /api/login`` is listed here so the allowlist seam
# is correct once login is implemented.
PUBLIC_ROUTES: set[tuple[str, str]] = {
    ("GET", "/api/health"),
    ("POST", "/api/login"),
}


def _json_response(status_code: int, body: dict, headers: Optional[dict] = None) -> dict:
    """Build an API Gateway proxy-integration JSON response."""
    merged = {"Content-Type": "application/json"}
    if headers:
        merged.update(headers)
    return {
        "statusCode": status_code,
        "headers": merged,
        "body": json.dumps(body),
    }


# --- Route handlers ---------------------------------------------------------


def health(event: dict, context: Any = None) -> dict:
    """``GET /api/health`` — liveness probe returning 200 (Req 10.2, 7.5).

    Requires no authentication.
    """
    return _json_response(200, {"status": "ok"})


# --- Login + rate-limit constants (Req 7.9) ---------------------------------

# Lockout policy (design.md → Authentication Design → "Rate limiting", Req 7.9):
# 5 consecutive failures within a 15-minute (900s) window lock the username out
# for a 15-minute period. ``config_repo`` tracks the per-username counter using
# the same window.
LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 15 * 60  # 900s

# A canonical, indistinguishable invalid-credentials response body (Req 7.4).
# Built fresh per call so callers never share/mutate a single dict.
def _invalid_credentials_response() -> dict:
    return _json_response(401, {"error": "invalid_credentials"})


def login(event: dict, context: Any = None) -> dict:
    """``POST /api/login`` — authenticate and issue a session JWT.

    Flow (design.md → Authentication Design → "Login and JWT"):

    1. Parse the body; a malformed/absent body yields the indistinguishable
       ``invalid_credentials`` response (Req 7.4) — we never disclose *why*.
    2. Rate-limit check: if the username already has 5+ failures within the
       15-minute window, reject with 429 ``too_many_attempts`` (Req 7.9).
    3. Read the Auth_Secret and verify the username + bcrypt password. On any
       mismatch (unknown user *or* wrong password) record a failure and return
       the identical ``invalid_credentials`` body without a token (Req 7.4).
    4. Valid credentials while ``must_reset`` is true → 403
       ``password_reset_required`` with no token (Req 7.7).
    5. Valid credentials → reset the failure counter and issue an HS256 JWT
       signed with the secret's ``jwt_signing_key``, subject = username;
       return 200 ``{token, expires_in}`` (Req 7.2/7.3).

    Any failure to read/parse the secret is masked as ``invalid_credentials`` so
    no internal detail leaks and the response stays indistinguishable.
    """
    try:
        body = _parse_json_body(event)
    except ValueError:
        return _invalid_credentials_response()

    if not isinstance(body, dict):
        return _invalid_credentials_response()

    username = body.get("username")
    password = body.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        return _invalid_credentials_response()

    # Rate-limit check *before* touching the secret (Req 7.9). A username that
    # has already reached the failure threshold inside the active window is
    # locked out for the remainder of the window.
    attempts = config_repo.get_login_attempts(username)
    if _is_locked_out(attempts):
        return _json_response(
            429,
            {"error": "too_many_attempts", "retry_after": LOGIN_WINDOW_SECONDS},
        )

    try:
        secret = secrets.get_secret()
    except Exception:  # noqa: BLE001 - never disclose secret-read failures
        # Treat an unreadable secret as an authentication failure so the
        # response remains indistinguishable and no internal detail leaks.
        config_repo.record_login_failure(
            username, window_seconds=LOGIN_WINDOW_SECONDS
        )
        return _invalid_credentials_response()

    stored_username = secret.get("username")
    stored_hash = secret.get("password_hash") or ""

    username_ok = username == stored_username
    # Always run bcrypt verification so timing does not disclose whether the
    # username matched; ``verify_password`` returns False for an empty hash.
    password_ok = secrets.verify_password(password, stored_hash)

    if not (username_ok and password_ok):
        # Indistinguishable failure: unknown user and wrong password are
        # treated identically and neither issues a token (Req 7.4).
        config_repo.record_login_failure(
            username, window_seconds=LOGIN_WINDOW_SECONDS
        )
        return _invalid_credentials_response()

    # Credentials are valid from here on.
    if secret.get("must_reset") is True:
        # A required password reset blocks login and issues no token (Req 7.7).
        # This is not a credential failure, so the counter is not incremented.
        return _json_response(403, {"error": "password_reset_required"})

    # Success resets the failure counter (Req 7.9) and issues a JWT (Req 7.2/7.3).
    config_repo.reset_login_attempts(username)
    token = issue_token(username, secret["jwt_signing_key"])
    return _json_response(
        200, {"token": token, "expires_in": DEFAULT_LIFETIME_SECONDS}
    )


def _is_locked_out(attempts: dict) -> bool:
    """Return True when ``attempts`` has reached the lockout threshold.

    ``config_repo`` only records failures inside the active 15-minute window
    (a failure past the window restarts the counter), so a stored ``count`` of
    5 or more means the username is currently locked out (Req 7.9).
    """
    return int(attempts.get("count", 0)) >= LOGIN_MAX_ATTEMPTS


def _parse_json_body(event: dict) -> Any:
    """Decode the JSON request body from an API Gateway proxy event.

    Returns the decoded value, or ``None`` when the body is missing. Raises
    ``ValueError`` when the body is present but not valid JSON.
    """
    raw = event.get("body")
    if raw is None or raw == "":
        return None
    if isinstance(raw, (dict, list)):
        # Some invokers/tests pass an already-decoded body.
        return raw
    return json.loads(raw)


def _actor_from_event(event: dict) -> str:
    """Return the actor for a request from the authenticated context seam.

    The full JWT/authenticated context is wired in Task 6. Until then this reads
    an actor placed on ``requestContext.authorizer`` (the seam the middleware
    will populate) if present, falling back to :data:`DEFAULT_ACTOR` so manual
    actions are recorded with a sensible actor rather than being blocked.
    """
    request_context = event.get("requestContext") or {}
    authorizer = request_context.get("authorizer") or {}
    actor = authorizer.get("actor") or authorizer.get("username")
    if isinstance(actor, str) and actor:
        return actor
    return DEFAULT_ACTOR


def manual_action(event: dict, context: Any = None) -> dict:
    """``POST /api/actions`` — manual start/stop by tag selector.

    Flow (design.md → "POST /api/actions (manual)"):

    - Parse + validate the body; invalid input -> 400 ``validation_error``
      (Req 4.6).
    - Resolve by tag selector, act per-instance, and record history via
      :func:`services.actions_service.execute_manual_action`.
    - No matches -> 200 ``no_instances_matched`` with an empty affected list
      (Req 4.4, 5.3).
    - Partial/total failure -> 502 ``action_failed`` with per-instance detail
      (Req 4.5).
    - Success -> 200 ``ok`` summarizing the affected instances (Req 4.1/4.2/4.3).
    - Tag-query failure -> 502 ``tag_query_failed`` (a failed outcome is recorded
      by the service layer, Req 5.4).
    - History write failure -> 500 ``history_write_failed`` (Req 6.8).
    """
    try:
        body = _parse_json_body(event)
    except ValueError:
        return _json_response(
            400, {"error": "validation_error", "detail": "malformed JSON body"}
        )

    try:
        request = parse_manual_action(body)
    except ManualActionValidationError as exc:
        return _json_response(
            400, {"error": "validation_error", "detail": exc.detail}
        )

    actor = _actor_from_event(event)

    try:
        outcome = execute_manual_action(request, actor=actor)
    except TagQueryError:
        # The tag query failed; the service records a failed outcome (Req 5.4).
        return _json_response(
            502,
            {"error": "tag_query_failed", "detail": "EC2 tag query failed"},
        )
    except HistoryWriteError:
        return _json_response(500, {"error": "history_write_failed"})

    affected = [
        {"instance_id": r.instance_id, "result": r.result}
        | ({"error": r.error} if r.error is not None else {})
        for r in outcome.results
    ]

    if outcome.disposition == "no_instances_matched":
        return _json_response(
            200, {"status": "no_instances_matched", "affected": []}
        )
    if outcome.disposition == "action_failed":
        return _json_response(
            502, {"error": "action_failed", "affected": affected}
        )
    return _json_response(200, {"status": "ok", "affected": affected})


# --- Password change (Req 8.2-8.6) ------------------------------------------

# Minimum length for a new password (design.md → "must_reset Bootstrap",
# Req 8.6). The rule also requires at least one letter and at least one digit.
PASSWORD_MIN_LENGTH = 12

# Human-readable description of the password rule, returned verbatim in the
# ``weak_password`` response so the caller knows what was not met (Req 8.6).
PASSWORD_RULE_DETAIL = "min 12 chars, at least one letter and one digit"


def _password_meets_rules(new_password: str) -> bool:
    """Return True iff ``new_password`` satisfies the password policy (Req 8.6).

    Rules: at least :data:`PASSWORD_MIN_LENGTH` characters, containing at least
    one letter and at least one digit.
    """
    if not isinstance(new_password, str) or len(new_password) < PASSWORD_MIN_LENGTH:
        return False
    has_letter = any(ch.isalpha() for ch in new_password)
    has_digit = any(ch.isdigit() for ch in new_password)
    return has_letter and has_digit


def change_password(event: dict, context: Any = None) -> dict:
    """``POST /api/password`` — change the password and clear ``must_reset``.

    Flow (design.md → "must_reset Bootstrap", REST API Contracts):

    - Requires a valid authenticated context; the auth middleware enforces the
      JWT before this handler runs and permits it even while ``must_reset`` is
      true (Req 8.3, the sole protected endpoint allowed in that state).
    - Parse the body and validate ``new_password`` against the password rules
      (≥12 chars, ≥1 letter, ≥1 digit). A missing/malformed body or a value
      failing the rules → 400 ``weak_password`` with detail and **without**
      modifying the secret (Req 8.6).
    - A compliant password → :func:`secrets.set_password` rehashes with bcrypt,
      rewrites the secret, and sets ``must_reset=false`` (Req 8.4, 8.5) → 200
      ``{status: password_changed}``.
    """
    try:
        body = _parse_json_body(event)
    except ValueError:
        return _json_response(
            400, {"error": "weak_password", "detail": PASSWORD_RULE_DETAIL}
        )

    new_password = body.get("new_password") if isinstance(body, dict) else None

    # Validate the new password *before* touching the secret so a weak password
    # never modifies stored state (Req 8.6).
    if not _password_meets_rules(new_password):
        return _json_response(
            400, {"error": "weak_password", "detail": PASSWORD_RULE_DETAIL}
        )

    # Rehash, rewrite the secret, and clear must_reset (Req 8.4, 8.5).
    secrets.set_password(new_password)
    return _json_response(200, {"status": "password_changed"})


# Route table skeleton: (method, path) -> handler. Only the health route is
# wired in Task 1; the remaining REST routes are added by later tasks.
ROUTE_TABLE: dict[tuple[str, str], Callable[[dict, Any], dict]] = {
    ("GET", "/api/health"): health,
    ("POST", "/api/login"): login,
    ("POST", "/api/actions"): manual_action,
    ("POST", "/api/password"): change_password,
}

# The single protected endpoint permitted while ``must_reset`` is true
# (Req 8.2, 8.3). Every other protected endpoint is gated with a
# ``password_change_required`` response until the password is changed.
PASSWORD_CHANGE_ROUTE: tuple[str, str] = ("POST", "/api/password")


# --- Auth middleware seam ---------------------------------------------------


def _bearer_token(event: dict) -> Optional[str]:
    """Extract the bearer token from the request's ``Authorization`` header.

    Accepts the standard ``Authorization: Bearer <token>`` form (case-insensitive
    header name and scheme). Returns ``None`` when no usable token is present.
    """
    headers = event.get("headers") or {}
    raw = None
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == "authorization":
            raw = value
            break
    if not isinstance(raw, str) or not raw.strip():
        return None

    parts = raw.strip().split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip() or None
    # Tolerate a bare token without the "Bearer" scheme.
    if len(parts) == 1:
        return parts[0] or None
    return None


def auth_middleware(event: dict, method: str, path: str) -> Optional[dict]:
    """Enforce JWT auth over ``/api/*`` (Req 7.5, 7.6).

    Returns ``None`` to allow the request to proceed, or an error response dict
    to short-circuit it.

    Public routes (``GET /api/health`` and ``POST /api/login``) always pass
    through unauthenticated. Every other ``/api/*`` request must present a
    valid, unexpired HS256 JWT signed with the Auth_Secret ``jwt_signing_key``;
    a missing, invalid, or expired token is rejected with 401 and the requested
    operation is not processed (Req 7.6). On success the authenticated username
    is written to ``requestContext.authorizer`` so protected routes know the
    actor.

    ``must_reset`` gating (Req 8.2): once the token is valid, if the Auth_Secret
    has ``must_reset`` set to true, every protected endpoint except
    ``POST /api/password`` is rejected with 403 ``password_change_required`` so
    the operator must change the password before using any other route. The
    password-change endpoint itself is always allowed (Req 8.3).
    """
    if (method, path) in PUBLIC_ROUTES:
        return None

    token = _bearer_token(event)
    if token is None:
        return _json_response(401, {"error": "unauthorized", "detail": "token missing"})

    try:
        secret = secrets.get_secret()
        signing_key = secret.get("jwt_signing_key") or ""
        claims = validate_token(token, signing_key)
    except InvalidTokenError:
        # Covers missing/malformed/tampered/expired tokens (Req 7.6, 7.8).
        return _json_response(
            401, {"error": "unauthorized", "detail": "token invalid or expired"}
        )
    except Exception:  # noqa: BLE001 - mask any secret-read failure as 401
        return _json_response(401, {"error": "unauthorized"})

    # Populate the actor context so protected routes know who is acting.
    username = claims.get("sub")
    request_context = event.setdefault("requestContext", {})
    authorizer = request_context.setdefault("authorizer", {})
    if isinstance(username, str) and username:
        authorizer["username"] = username

    # must_reset gating (Req 8.2): while a reset is required, only the
    # password-change endpoint may proceed; all other protected routes are
    # refused with a password-change-required response.
    if secret.get("must_reset") is True and (method, path) != PASSWORD_CHANGE_ROUTE:
        return _json_response(403, {"error": "password_change_required"})

    return None


# --- HTTP entry point -------------------------------------------------------


def _extract_method_and_path(event: dict) -> tuple[str, str]:
    """Pull the HTTP method and path from an API Gateway REST proxy event."""
    method = event.get("httpMethod", "")
    path = event.get("path") or ""
    return method, path


def route_http(event: dict, context: Any = None) -> dict:
    """Route an HTTP_Invocation.

    Paths under ``/api/`` are dispatched through the auth middleware to the REST
    route table (Req 10.2). Non-API paths fall through to the SPA seam
    (Req 10.3, 10.4). Unhandled errors are masked as a generic 500 (Req 10.7).
    """
    method, path = _extract_method_and_path(event)

    try:
        if path.startswith("/api/"):
            blocked = auth_middleware(event, method, path)
            if blocked is not None:
                return blocked

            route = ROUTE_TABLE.get((method, path))
            if route is None:
                return _json_response(404, {"error": "not_found"})
            return route(event, context)

        # Non-/api paths: SPA static asset / index.html fallback seam
        # (Req 10.3, 10.4), implemented in a later task.
        return serve_spa(event, context)
    except Exception:  # noqa: BLE001 - error masking is the point (Req 10.7)
        return _json_response(500, {"error": "internal_error"})


def serve_spa(event: dict, context: Any = None) -> dict:
    """SPA static-asset / ``index.html`` fallback seam (Req 10.3, 10.4).

    Serving the bundled SPA from ``static/`` is implemented in a later task once
    the frontend bundle exists. For now this returns a placeholder HTML response
    so the non-API routing path is wired end-to-end.
    """
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "text/html"},
        "body": "<!doctype html><title>AWS-FinOps-Scheduler</title>",
    }
