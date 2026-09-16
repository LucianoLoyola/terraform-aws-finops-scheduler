"""Task 17.3 — packaged-artifact smoke tests for SPA serving.

Verifies that, once the frontend bundle has been built into ``backend/static``,
the Lambda serves ``index.html`` for a non-``/api/`` path and a bundled asset
for an asset path (Req 10.3, 10.4).

These tests are skipped when the SPA bundle has not been built (``static`` holds
only the ``.gitkeep`` placeholder) so the suite stays green on a fresh checkout;
they run after ``scripts/build.sh`` (and in CI after the build step).
"""

from __future__ import annotations

import os

import pytest

import router

_STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")
_INDEX = os.path.join(_STATIC_DIR, "index.html")
_ASSETS_DIR = os.path.join(_STATIC_DIR, "assets")

_bundle_built = os.path.isfile(_INDEX)

pytestmark = pytest.mark.skipif(
    not _bundle_built,
    reason="SPA bundle not built (run scripts/build.sh); static/ has no index.html",
)


def _first_asset_path() -> str | None:
    """Return a bundled asset request path like ``/assets/index-<hash>.js``."""
    if not os.path.isdir(_ASSETS_DIR):
        return None
    for name in sorted(os.listdir(_ASSETS_DIR)):
        if name.endswith((".js", ".css")):
            return f"/assets/{name}"
    return None


def test_non_api_path_serves_index_html() -> None:
    # A client-side route (not under /api/, not a static asset) returns the SPA
    # index.html with an HTML content type (Req 10.3).
    response = router.route_http({"httpMethod": "GET", "path": "/rules"})
    assert response["statusCode"] == 200
    assert "text/html" in response["headers"]["Content-Type"]
    assert "<!doctype html" in response["body"].lower() or "<html" in response["body"].lower()


def test_root_path_serves_index_html() -> None:
    response = router.route_http({"httpMethod": "GET", "path": "/"})
    assert response["statusCode"] == 200
    assert "text/html" in response["headers"]["Content-Type"]


def test_bundled_asset_is_served_with_its_content_type() -> None:
    asset_path = _first_asset_path()
    if asset_path is None:
        pytest.skip("no bundled assets present")
    response = router.route_http({"httpMethod": "GET", "path": asset_path})
    assert response["statusCode"] == 200
    ctype = response["headers"]["Content-Type"]
    if asset_path.endswith(".js"):
        assert "javascript" in ctype
    elif asset_path.endswith(".css"):
        assert "css" in ctype
