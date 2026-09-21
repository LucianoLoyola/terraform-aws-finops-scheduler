"""Local HTTP server that runs the AWS-FinOps-Scheduler exactly like production,
but against a local cloud emulator (Floci/LocalStack on :4566) — zero AWS cost.

It translates incoming HTTP requests into API Gateway REST proxy events and
feeds them to the real Lambda entrypoint (``handler.handler``). ``/api/*`` goes
to the REST API; everything else falls through to the SPA served from
``backend/static`` (built by ``scripts/build.sh`` / ``npm run build``).

Usage:

    export AWS_ENDPOINT_URL=http://localhost:4566
    export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1
    export RULES_TABLE=rules HISTORY_TABLE=history CONFIG_TABLE=config AUTH_SECRET_ID=Auth_Secret
    export SCHEDULER_TARGET_LAMBDA_ARN=arn:aws:lambda:us-east-1:000000000000:function:finops
    export SCHEDULER_ROLE_ARN=arn:aws:iam::000000000000:role/finops-scheduler
    export SCHEDULER_GROUP_NAME=finops-scheduler
    backend/.venv/bin/python scripts/serve_local.py --port 8000

Developer tooling only; it never talks to a real AWS account.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

import handler  # noqa: E402
from repositories import dynamo  # noqa: E402
from auth import secrets  # noqa: E402
from services import ec2_service, scheduler_service  # noqa: E402


def _to_api_gateway_event(method: str, path: str, headers: dict, body: bytes) -> dict:
    """Build an API-Gateway-REST-proxy-shaped event from an HTTP request."""
    parsed = urlparse(path)
    return {
        "httpMethod": method,
        "path": parsed.path,
        "queryStringParameters": None,
        "headers": {k: v for k, v in headers.items()},
        "requestContext": {"identity": {"sourceIp": "127.0.0.1"}},
        "body": body.decode("utf-8") if body else None,
        "isBase64Encoded": False,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "FinOpsLocal/1.0"

    def log_message(self, fmt, *args):  # keep the console readable
        sys.stderr.write("  %s %s\n" % (self.command, self.path))

    def _dispatch(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length) if length else b""
        event = _to_api_gateway_event(self.command, self.path, self.headers, body)

        try:
            resp = handler.handler(event)
        except Exception as exc:  # surface unexpected errors during local dev
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "local_server_error", "detail": str(exc)}).encode())
            return

        status = int(resp.get("statusCode", 200))
        headers = resp.get("headers", {}) or {}
        raw = resp.get("body", "")
        payload = base64.b64decode(raw) if resp.get("isBase64Encoded") else raw.encode("utf-8")

        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _dispatch
    do_POST = _dispatch
    do_PUT = _dispatch
    do_DELETE = _dispatch


def main() -> int:
    parser = argparse.ArgumentParser(description="Serve AWS-FinOps-Scheduler locally.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()

    # Ensure cached boto3 clients pick up AWS_ENDPOINT_URL.
    dynamo.reset_clients()
    secrets.reset_client()
    ec2_service.reset_client()
    scheduler_service.reset_client()

    endpoint = os.environ.get("AWS_ENDPOINT_URL", "(default AWS)")
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"AWS-FinOps-Scheduler local server")
    print(f"  emulator : {endpoint}")
    print(f"  UI + API : http://{args.host}:{args.port}")
    print("  Ctrl-C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
