# Local testing (zero AWS cost)

You can run and test the entire AWS-FinOps-Scheduler stack locally, without an
AWS account and without incurring any cost, using a local cloud emulator that
speaks the AWS APIs on `http://localhost:4566`. Two emulators work
interchangeably:

- **[Floci](https://floci.io/)** — MIT-licensed, no auth token, drop-in on port 4566.
- **[LocalStack](https://localstack.cloud/)** — same port; community edition.

The app's boto3 clients and the Terraform provider are pointed at the emulator
with the standard `AWS_ENDPOINT_URL` environment variable — no code changes.

> This is developer tooling. Nothing here touches a real AWS account.

## Prerequisites

- Docker (for the emulator container)
- Python venv for the backend (`backend/.venv`, deps from `requirements-dev.txt`)
- Node >= 20 for building the SPA (`nvm use 20`)

## 1. Start the emulator

### Floci

```bash
curl -fsSL https://floci.io/install.sh | sh   # review the installer first
floci start                                    # serves on http://localhost:4566
floci doctor                                   # sanity-check the environment
```

### or LocalStack

```bash
localstack start -d
```

## 2. Point the app at the emulator

```bash
export AWS_ENDPOINT_URL=http://localhost:4566
export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1
export RULES_TABLE=rules HISTORY_TABLE=history CONFIG_TABLE=config AUTH_SECRET_ID=Auth_Secret
export SCHEDULER_TARGET_LAMBDA_ARN=arn:aws:lambda:us-east-1:000000000000:function:finops
export SCHEDULER_ROLE_ARN=arn:aws:iam::000000000000:role/finops-scheduler
export SCHEDULER_GROUP_NAME=finops-scheduler
```

## 3. End-to-end smoke test (headless)

Provisions the tables/secret/EC2 in the emulator and drives the real Lambda
handler through the full flow (login → forced password change → login → create
rule → manual action → history → scheduled execution):

```bash
backend/.venv/bin/python scripts/e2e_local.py
```

All checks should print `✓`.

## 4. Run the app in a browser

Build the SPA, then start the local server (serves `/api/*` via the real Lambda
handler and the SPA from `backend/static`):

```bash
# build the SPA once (emits into backend/static)
( cd frontend && nvm use 20 && npm install --legacy-peer-deps && npm run build )

# serve API + UI on http://localhost:8000
backend/.venv/bin/python scripts/serve_local.py --port 8000
```

Seed an operator credential in the emulator (username `ops`, temporary password,
`must_reset=true` so the first login forces a password change — exactly like a
real deploy):

```bash
backend/.venv/bin/python - <<'PY'
import json, os, sys, boto3
sys.path.insert(0, "backend")
from auth import secrets
sm = boto3.client("secretsmanager", endpoint_url=os.environ["AWS_ENDPOINT_URL"], region_name="us-east-1")
payload = {"username": "ops",
           "password_hash": secrets.hash_password("ChangeMe-1234"),
           "jwt_signing_key": "local-dev-signing-key-abcdefghijklmnop",
           "must_reset": True}
try:
    sm.create_secret(Name="Auth_Secret", SecretString=json.dumps(payload))
except sm.exceptions.ResourceExistsException:
    sm.put_secret_value(SecretId="Auth_Secret", SecretString=json.dumps(payload))
print("seeded: ops / ChangeMe-1234 (must_reset=true)")
PY
```

Open <http://localhost:8000>, sign in with `ops` / `ChangeMe-1234`, set a new
password (≥ 12 chars, at least one letter and one digit), then use the tool.

### First-login (must_reset) flow

A login with valid credentials while `must_reset` is true returns `403
password_reset_required` **with a limited-scope `reset_token`** in the body.
That token authenticates **only** `POST /api/password` (the middleware rejects
it on any other route). The UI captures it automatically and uses it to set the
new password, after which normal login issues a full session JWT.

## What this does and does not cover

- **Covers**: all application logic against real-emulated AWS services
  (DynamoDB, Secrets Manager, EC2, EventBridge Scheduler): auth/JWT, rules,
  preset→cron, scheduled execution, manual actions, history + TTL, and the SPA.
- **Partial fidelity**: the private-network layer (VPC interface endpoint,
  private custom domain, Route53) is emulated only partially. That layer — the
  only one with a fixed AWS cost — is best validated in a real account.

## Terraform dry-run against the emulator (optional)

Point the AWS provider at the emulator with throwaway credentials and run
`plan`/`apply` locally to catch typos and drift before touching a real account.
See the emulator docs for the provider `endpoints {}` overrides. `terraform apply`
against a real AWS account is intentionally never run by this tooling.
