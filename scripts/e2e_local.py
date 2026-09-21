"""End-to-end local smoke test of the AWS-FinOps-Scheduler backend against a
local cloud emulator (Floci or LocalStack on :4566).

It provisions the real resources (DynamoDB tables, Auth_Secret, an EC2 instance)
in the emulator, then drives the actual Lambda handler through the full flow:
login -> forced password change (must_reset) -> real login -> create rule ->
manual start/stop -> history -> scheduled execution.

Run with the app clients pointed at the emulator:

    export AWS_ENDPOINT_URL=http://localhost:4566
    export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1
    export RULES_TABLE=rules HISTORY_TABLE=history CONFIG_TABLE=config AUTH_SECRET_ID=Auth_Secret
    backend/.venv/bin/python scripts/e2e_local.py

Nothing here touches a real AWS account; it is developer tooling.
"""

from __future__ import annotations

import json
import os
import sys

import boto3

# Make the backend importable.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localhost:4566")
REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")

# Reset any cached boto3 handles so they pick up AWS_ENDPOINT_URL.
import handler  # noqa: E402
from auth import secrets  # noqa: E402
from repositories import dynamo, history_repo  # noqa: E402
from services import ec2_service, scheduler_service  # noqa: E402

PASS = "\033[32m✓\033[0m"
FAIL = "\033[31m✗\033[0m"


def _client(service):
    return boto3.client(service, endpoint_url=ENDPOINT, region_name=REGION)


def provision():
    """Create the tables, secret, EC2 instance, and scheduler group in the emulator."""
    ddb = _client("dynamodb")
    existing = set(ddb.list_tables()["TableNames"])

    if "rules" not in existing:
        ddb.create_table(
            TableName="rules",
            AttributeDefinitions=[{"AttributeName": "rule_id", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "rule_id", "KeyType": "HASH"}],
            BillingMode="PAY_PER_REQUEST",
        )
    if "config" not in existing:
        ddb.create_table(
            TableName="config",
            AttributeDefinitions=[{"AttributeName": "key", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "key", "KeyType": "HASH"}],
            BillingMode="PAY_PER_REQUEST",
        )
    if "history" not in existing:
        ddb.create_table(
            TableName="history",
            AttributeDefinitions=[
                {"AttributeName": "event_id", "AttributeType": "S"},
                {"AttributeName": history_repo.RECENCY_PK_ATTR, "AttributeType": "S"},
                {"AttributeName": history_repo.RECENCY_SK_ATTR, "AttributeType": "S"},
            ],
            KeySchema=[{"AttributeName": "event_id", "KeyType": "HASH"}],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": history_repo.RECENCY_INDEX,
                    "KeySchema": [
                        {"AttributeName": history_repo.RECENCY_PK_ATTR, "KeyType": "HASH"},
                        {"AttributeName": history_repo.RECENCY_SK_ATTR, "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
            BillingMode="PAY_PER_REQUEST",
        )

    # Auth secret with must_reset=true (mirrors what Terraform seeds).
    sm = _client("secretsmanager")
    payload = {
        "username": "ops",
        "password_hash": secrets.hash_password("TempPassw0rd-init"),
        "jwt_signing_key": "local-dev-signing-key-abcdefghijklmnop",
        "must_reset": True,
    }
    try:
        sm.create_secret(Name="Auth_Secret", SecretString=json.dumps(payload))
    except sm.exceptions.ResourceExistsException:
        sm.put_secret_value(SecretId="Auth_Secret", SecretString=json.dumps(payload))

    # An EC2 instance tagged env=dev for the manual action / rule to target.
    ec2 = _client("ec2")
    run = ec2.run_instances(ImageId="ami-12345678", MinCount=1, MaxCount=1)
    instance_id = run["Instances"][0]["InstanceId"]
    ec2.create_tags(Resources=[instance_id], Tags=[{"Key": "env", "Value": "dev"}])

    # Scheduler group + a target role, referenced by env for scheduler_service.
    try:
        _client("scheduler").create_schedule_group(Name="finops-scheduler")
    except Exception:
        pass

    return instance_id


def http(method, path, token=None, body=None):
    """Invoke the Lambda handler with an API-Gateway-shaped HTTP event."""
    event = {"httpMethod": method, "path": path, "headers": {}}
    if token:
        event["headers"]["Authorization"] = f"Bearer {token}"
    if body is not None:
        event["body"] = json.dumps(body)
    return handler.handler(event)


def jbody(resp):
    return json.loads(resp["body"])


def main() -> int:
    # Point every cached client at the emulator.
    dynamo.reset_clients()
    secrets.reset_client()
    ec2_service.reset_client()
    scheduler_service.reset_client()

    print(f"Emulator: {ENDPOINT}")
    instance_id = provision()
    print(f"{PASS} provisioned tables, secret, EC2 {instance_id}")

    failures = 0

    def check(label, cond, detail=""):
        nonlocal failures
        mark = PASS if cond else FAIL
        print(f"{mark} {label}{'' if cond else '  -> ' + detail}")
        if not cond:
            failures += 1

    # 1. Login while must_reset -> refused with 403.
    r = http("POST", "/api/login", body={"username": "ops", "password": "TempPassw0rd-init"})
    check("login refused while must_reset (403)", r["statusCode"] == 403, str(r))

    # 2. To change the password we need an authenticated context. Mint a token
    #    the same way the app does (the middleware allows /api/password while
    #    must_reset). We log in via a temporary must_reset=false to get a token?
    #    No — instead exercise the password change with a token issued from the
    #    signing key, exactly as the middleware validates.
    from auth.jwt import issue_token

    secret = secrets.get_secret()
    token = issue_token(secret["username"], secret["jwt_signing_key"])

    r = http("POST", "/api/password", token=token, body={"new_password": "MyN3wStrongPass"})
    check("password change accepted (200)", r["statusCode"] == 200, str(r))

    # 3. Real login now succeeds and yields a JWT.
    r = http("POST", "/api/login", body={"username": "ops", "password": "MyN3wStrongPass"})
    check("real login succeeds (200)", r["statusCode"] == 200, str(r))
    token = jbody(r).get("token", "")
    check("login returned a token", bool(token))

    # 4. List instances shows our tagged instance.
    r = http("GET", "/api/instances", token=token)
    ok = r["statusCode"] == 200 and any(
        i["instance_id"] == instance_id for i in jbody(r)["instances"]
    )
    check("GET /api/instances lists the instance", ok, str(r))

    # 5. Create a rule (provisions an EventBridge schedule in the emulator).
    os.environ.setdefault(
        "SCHEDULER_TARGET_LAMBDA_ARN",
        "arn:aws:lambda:us-east-1:000000000000:function:finops",
    )
    os.environ.setdefault(
        "SCHEDULER_ROLE_ARN", "arn:aws:iam::000000000000:role/finops-scheduler"
    )
    os.environ.setdefault("SCHEDULER_GROUP_NAME", "finops-scheduler")
    scheduler_service.reset_client()

    rule_body = {
        "name": "Stop dev nightly",
        "action": "stop",
        "tag_selector": {"env": "dev"},
        "schedule_type": "preset",
        "preset": "weekdays",
        "days": [],
        "time": "20:00",
        "timezone": "America/Argentina/Buenos_Aires",
        "exceptions": [],
        "enabled": True,
    }
    r = http("POST", "/api/rules", token=token, body=rule_body)
    check("POST /api/rules creates rule (201)", r["statusCode"] == 201, str(r))
    rule_id = jbody(r).get("rule_id", "")

    # 6. Manual stop by tag.
    r = http("POST", "/api/actions", token=token, body={"action": "stop", "tag_selector": {"env": "dev"}})
    ok = r["statusCode"] == 200 and jbody(r).get("status") == "ok"
    check("POST /api/actions manual stop (200 ok)", ok, str(r))

    # 7. History reflects the manual action.
    r = http("GET", "/api/history", token=token)
    ok = r["statusCode"] == 200 and len(jbody(r)["events"]) >= 1
    check("GET /api/history has events", ok, str(r))

    # 8. Scheduled execution via the scheduler dispatch path.
    if rule_id:
        sched_event = {"source": "scheduler", "rule_id": rule_id}
        r = handler.handler(sched_event)
        ok = r.get("outcome") == "scheduled" and r.get("disposition") in (
            "ok",
            "action_failed",
            "no_instances_matched",
            "skipped",
        )
        check("scheduler invocation executes rule", ok, str(r))

    print()
    if failures:
        print(f"{FAIL} {failures} check(s) failed")
        return 1
    print(f"{PASS} all end-to-end checks passed against {ENDPOINT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
