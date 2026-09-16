"""Task 9 — property coverage for invocation dispatch, HTTP routing, and error masking.

- **Property 29** (9.1): invocation dispatch classification (Req 10.1, 10.5, 10.6).
- **Property 30** (9.2): HTTP request routing and SPA fallback (Req 10.2, 10.3, 10.4).
- **Property 31** (9.3): unhandled REST errors are masked (Req 10.7).

These target the pure dispatch/routing logic in :mod:`handler` and :mod:`router`;
AWS-facing routes are not exercised here (they are covered elsewhere), so the
public, no-AWS paths (health, unknown routes, SPA fallback) are used.
"""

from __future__ import annotations

import json

from hypothesis import given, settings
from hypothesis import strategies as st

import handler
import router


# --- 9.1 / Property 29: invocation dispatch classification -------------------
# Feature: aws-finops-scheduler, Property 29: Invocation dispatch classification


@settings(max_examples=100, deadline=None)
@given(
    method=st.sampled_from(["GET", "POST", "PUT", "DELETE"]),
    path=st.text(min_size=0, max_size=20),
)
def test_http_events_classified_as_http(method: str, path: str) -> None:
    # An event carrying httpMethod is always HTTP (Req 10.1).
    assert handler.classify_invocation({"httpMethod": method, "path": path}) == handler.INVOCATION_HTTP


@settings(max_examples=100, deadline=None)
@given(rule_id=st.text(min_size=1, max_size=40))
def test_scheduler_events_classified_as_scheduler(rule_id: str) -> None:
    event = {"source": "scheduler", "rule_id": rule_id}
    assert handler.classify_invocation(event) == handler.INVOCATION_SCHEDULER


@settings(max_examples=100, deadline=None)
@given(
    payload=st.dictionaries(
        st.text(min_size=1, max_size=8),
        st.text(max_size=8),
        max_size=4,
    )
)
def test_unknown_events_are_rejected_without_routing(payload: dict) -> None:
    # Exclude the shapes that are HTTP or scheduler so we only test "neither".
    is_http = "httpMethod" in payload or "requestContext" in payload
    is_sched = payload.get("source") == "scheduler" and "rule_id" in payload
    if is_http or is_sched:
        return
    assert handler.classify_invocation(payload) == handler.INVOCATION_UNKNOWN
    # And such an invocation is rejected with an error outcome, not routed (Req 10.6).
    response = handler.handler(payload)
    assert response["outcome"] == "error"
    assert response["routed"] is False


# --- 9.2 / Property 30: HTTP request routing and SPA fallback ----------------
# Feature: aws-finops-scheduler, Property 30: HTTP request routing and SPA fallback


# Non-/api paths, drawn to avoid the "/api/" prefix so they hit the SPA seam.
_non_api_paths = st.text(min_size=0, max_size=30).filter(
    lambda p: not p.startswith("/api/")
)


# Client-side route paths that never collide with a real bundled asset (no dot,
# so no file extension) — these must always fall back to index.html.
_spa_route_paths = st.text(
    alphabet=st.characters(min_codepoint=97, max_codepoint=122),
    min_size=0,
    max_size=20,
).map(lambda s: "/" + s)


@settings(max_examples=100, deadline=None)
@given(path=_spa_route_paths)
def test_non_api_paths_serve_the_spa_with_html(path: str) -> None:
    # A non-/api client-side route (no extension) returns index.html with an
    # HTML content type (Req 10.3). A 200 status is always returned for the SPA
    # fallback path.
    response = router.route_http({"httpMethod": "GET", "path": path})
    assert response["statusCode"] == 200
    assert response["headers"]["Content-Type"].startswith("text/html")


@settings(max_examples=100, deadline=None)
@given(method=st.sampled_from(["GET", "POST", "PUT", "DELETE"]))
def test_public_api_paths_route_to_rest_handler(method: str) -> None:
    # A path under /api/ is routed to the REST layer; the public health route
    # yields an API-Gateway-shaped JSON response (Req 10.2). Using a public
    # route avoids the auth/AWS dependency while still proving /api/ routing.
    response = router.route_http({"httpMethod": "GET", "path": "/api/health"})
    assert response["statusCode"] == 200
    assert response["headers"]["Content-Type"] == "application/json"
    assert json.loads(response["body"]) == {"status": "ok"}


# --- 9.3 / Property 31: unhandled REST errors are masked ---------------------
# Feature: aws-finops-scheduler, Property 31: Unhandled REST errors are masked


@settings(max_examples=100, deadline=None)
@given(detail=st.text(min_size=1, max_size=40))
def test_unhandled_errors_are_masked_as_generic_500(detail: str) -> None:
    # Force the health handler to raise an arbitrary unhandled error; the router
    # boundary must convert it to a generic 500 without leaking internal detail
    # (Req 10.7). The route table is patched/restored manually (Hypothesis does
    # not reset function-scoped fixtures between generated inputs).
    key = ("GET", "/api/health")
    original = router.ROUTE_TABLE[key]

    internal_message = f"internal-secret-marker: {detail}"

    def _boom(event, context=None):
        raise RuntimeError(internal_message)

    router.ROUTE_TABLE[key] = _boom
    try:
        response = router.route_http({"httpMethod": "GET", "path": "/api/health"})
    finally:
        router.ROUTE_TABLE[key] = original

    assert response["statusCode"] == 500
    body = json.loads(response["body"])
    assert body == {"error": "internal_error"}
    # The internal exception message is not leaked anywhere in the response.
    assert internal_message not in response["body"]
    assert "internal-secret-marker" not in response["body"]
