# Design Document

## Overview

AWS-FinOps-Scheduler is a single-account, serverless tool for scheduled and manual start/stop of Amazon EC2 instances. It is delivered as a reusable Terraform module and runs entirely on scale-to-zero components to minimize operating cost. The MVP targets EC2 only, but the internal services layer is abstracted around a *resource provider* concept so RDS, ECS, EKS, and Elastic Beanstalk can be added later without rewriting the core.

The whole runtime is a **single AWS Lambda** (`Compute_Lambda`, Python + boto3) that plays three roles:

1. **REST API** under `/api/*` (rules CRUD, manual actions, history, auth).
2. **Static host** for the React SPA (`Web_UI`), including SPA-route fallback to `index.html`.
3. **Scheduled executor** invoked by EventBridge Scheduler with a `{"source":"scheduler","rule_id":...}` payload.

State lives in **three DynamoDB tables** (`rules`, `history`, `config`). Scheduling is delegated to **one EventBridge Scheduler schedule per rule**, using native timezone support so rules fire at local wall-clock time. Authentication is self-contained: credentials and a JWT signing key are stored in a **Secrets Manager secret** locked down to the Lambda role via a resource policy.

The system has **zero public internet exposure**. It is fronted by a **PRIVATE API Gateway REST API** reachable only through a VPC Interface Endpoint (`execute-api`), with a private custom domain served through Route53 and ACM. An optional SSM-based bastion provides access for operators without VPN/Direct Connect.

### Design Goals and Guiding Principles

- **Minimum cost**: Lambda + DynamoDB on-demand + EventBridge Scheduler + one interface endpoint. No always-on compute, no NAT, no ALB.
- **Zero public exposure**: PRIVATE REST API + resource policy pinned to the VPC endpoint.
- **Self-contained auth**: no dependency on Cognito/IdP; a single operator credential bootstrapped by Terraform with forced first-login reset.
- **Extensibility**: `services/` abstracts a resource provider interface; EC2 is the only implementation in the MVP.
- **Reusability**: flat Terraform module published to the public Terraform Registry, consumable via Terragrunt.

### Key Design Decisions (Rationale Summary)

| Decision | Rationale | Tradeoff |
|----------|-----------|----------|
| Single Lambda serving API + SPA + scheduler | Fewer moving parts, lower cost, one deployment artifact | Larger deployment bundle; cold-start serves both concerns |
| One EventBridge Scheduler schedule per rule | Native IANA timezone support; no per-minute polling Lambda; scale-to-zero | Schedule quota per account; must keep schedule and rule in sync |
| Exceptions handled at execution time (not in cron) | Cron cannot express arbitrary date exclusions | Schedule still fires; Lambda short-circuits and records `skipped` |
| Password bootstrap via `must_reset` flag | Terraform cannot bcrypt-hash natively; avoids a bootstrap Lambda/`null_resource` | Initial password is a temporary plaintext in the secret until first login change |
| PRIVATE API Gateway + custom domain + access association | Zero public exposure with a friendly private hostname | Domain association is region/endpoint-specific; bastion path can't resolve the friendly name natively |
| bcrypt via `passlib` | Battle-tested, adaptive hashing | Adds a bundled dependency |

## Architecture

### System Context

```mermaid
graph TB
    Operator[FinOps Operator]
    subgraph VPC[Customer VPC private]
        VPCE[VPC Interface Endpoint execute-api]
        Bastion[Optional Bastion t4g.nano SSM]
    end
    subgraph AWS[AWS Account]
        R53[Route53 Private Hosted Zone]
        ACM[ACM Regional Cert]
        APIGW[API Gateway REST PRIVATE]
        Lambda[Compute_Lambda Python plus boto3]
        DDB[(DynamoDB rules history config)]
        SM[Secrets Manager Auth_Secret]
        SCH[EventBridge Scheduler one per rule]
        EC2[EC2 Instances]
    end

    Operator -->|VPN or Direct Connect| R53
    Operator -->|SSM Port Forwarding| Bastion
    Bastion --> VPCE
    R53 --> VPCE
    VPCE --> APIGW
    ACM -.serves TLS.-> APIGW
    APIGW -->|proxy integration| Lambda
    Lambda --> DDB
    Lambda --> SM
    Lambda -->|CRUD schedules| SCH
    Lambda -->|describe start stop| EC2
    SCH -->|scheduler invocation| Lambda
```

### Invocation Dispatch

The Lambda entrypoint distinguishes the two invocation shapes before any business logic runs (Req 10.1).

```mermaid
flowchart TD
    Start[Lambda invoked with event] --> Check{event has httpMethod / requestContext?}
    Check -->|Yes| HTTP[HTTP_Invocation]
    Check -->|No, source == scheduler| SCHED[Scheduler_Invocation]
    Check -->|Neither| ERR[Reject: unknown invocation, error outcome]

    HTTP --> Api{path starts with /api/?}
    Api -->|Yes| Router[REST API router + auth middleware]
    Api -->|No| Static{matches bundled asset?}
    Static -->|Yes| Asset[Return asset + content-type]
    Static -->|No| Spa[Return index.html text/html]

    SCHED --> Exec[Scheduled execution handler]
```

### Backend Layered Architecture

```mermaid
graph TD
    handler[handler.py entrypoint / dispatch]
    router[router.py routing + SPA fallback + auth middleware]

    subgraph auth
        secrets[secrets.py get/put + bcrypt]
        jwtmod[jwt.py HS256 issue/validate]
    end
    subgraph domain
        rules[rules.py Rule model + validation]
        schedule[schedule.py preset to cron + tz + exceptions]
        history[history.py event model + TTL]
    end
    subgraph repositories
        dynamo[dynamo.py base + retry]
        rulesrepo[rules_repo.py]
        historyrepo[history_repo.py]
        configrepo[config_repo.py]
    end
    subgraph services
        provider[resource_provider.py abstract interface]
        ec2svc[ec2_service.py resolve by tags + start/stop]
        schedsvc[scheduler_service.py EventBridge CRUD]
    end
    staticdir[static/ SPA bundle]

    handler --> router
    handler --> schedule
    router --> auth
    router --> domain
    router --> services
    router --> staticdir
    domain --> repositories
    services --> repositories
    ec2svc -.implements.-> provider
```

The dependency direction is strictly downward: `handler → router → {domain, services} → repositories`. `domain` holds pure logic (validation, cron translation, TTL math) with no AWS calls, which is what makes it directly property-testable. `services` and `repositories` own all AWS I/O.

### Extensibility: Resource Provider Abstraction

`services/resource_provider.py` defines the contract every compute type must satisfy:

```python
class ResourceProvider(Protocol):
    resource_type: str  # "ec2", future: "rds", "ecs", ...

    def resolve(self, tag_selector: dict[str, str]) -> list[str]:
        """Return resource identifiers matching every tag key/value pair."""

    def start(self, resource_ids: list[str]) -> list["ActionResult"]:
        """Start resources; one result per resource, errors captured inline."""

    def stop(self, resource_ids: list[str]) -> list["ActionResult"]:
        """Stop resources; one result per resource, errors captured inline."""
```

The MVP ships only `EC2Provider`. A provider registry maps `resource_type → provider`; rules default to `ec2`. Adding RDS later means implementing the protocol and registering it — the router, domain, and history layers stay unchanged.

## Components and Interfaces

### Backend Modules

| Module | Responsibility | AWS I/O |
|--------|----------------|---------|
| `handler.py` | Lambda entrypoint; classify invocation (HTTP vs scheduler vs unknown); delegate | none |
| `router.py` | Match `/api/*` routes, static assets, SPA fallback; run auth middleware; convert exceptions to safe error responses | none |
| `auth/secrets.py` | Read/write `Auth_Secret`; bcrypt hash + verify (`passlib`) | Secrets Manager |
| `auth/jwt.py` | Issue/validate HS256 JWT; enforce `exp` | none |
| `domain/rules.py` | `Rule` dataclass; field validation (action, time, timezone, tag selector, exceptions, preset/cron) | none |
| `domain/schedule.py` | Preset→cron translation; IANA tz validation; exception-date evaluation | none |
| `domain/history.py` | `HistoryEvent` model; TTL computation | none |
| `repositories/dynamo.py` | Base client, retry-up-to-3 wrapper, marshalling | DynamoDB |
| `repositories/rules_repo.py` | CRUD on `rules` table | DynamoDB |
| `repositories/history_repo.py` | Put + query-by-recency on `history` table | DynamoDB |
| `repositories/config_repo.py` | Read/write `config` table | DynamoDB |
| `services/ec2_service.py` | Resolve instances by tags; start/stop; per-instance results | EC2 |
| `services/scheduler_service.py` | Create/update/delete EventBridge Scheduler schedule per rule | Scheduler |

### Frontend (Web_UI)

React + Vite + TypeScript. Component library (shadcn/ui or Mantine) fixed at implementation time. Bundle is built and copied into `static/` for the Lambda to serve.

- **Pages**: `Login`, `Instances`, `Rules`, `History`.
- **ScheduleBuilder** component: visual rule builder with preset selector (everyday / weekdays L–V / specific weekdays / specific days of month), time + IANA timezone pickers, custom-cron mode, and exception-date management.
- **`api/client.ts`**: thin fetch wrapper that attaches the JWT `Authorization: Bearer <token>` header and handles 401 → redirect to login, and the `password change required` flow.

### REST API Contracts

All request/response bodies are JSON. All endpoints except `POST /api/login` and `GET /api/health` require a valid JWT (Req 7.5).

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/api/health` | none | Liveness probe |
| `POST` | `/api/login` | none | Authenticate, return JWT |
| `POST` | `/api/password` | JWT (allowed while `must_reset`) | Change password |
| `GET` | `/api/rules` | JWT | List rules |
| `POST` | `/api/rules` | JWT | Create rule (+ provision schedule) |
| `GET` | `/api/rules/{rule_id}` | JWT | Get rule |
| `PUT` | `/api/rules/{rule_id}` | JWT | Edit rule (+ update schedule) |
| `DELETE` | `/api/rules/{rule_id}` | JWT | Delete rule (+ delete schedule) |
| `POST` | `/api/actions` | JWT | Manual start/stop by tag selector |
| `GET` | `/api/instances` | JWT | List EC2 instances (for the UI) |
| `GET` | `/api/history` | JWT | List history, most-recent-first |

**`POST /api/login`**

```jsonc
// request
{ "username": "ops", "password": "..." }
// 200
{ "token": "<jwt>", "expires_in": 900 }
// 401 (invalid, does not disclose which field)  Req 7.4
{ "error": "invalid_credentials" }
// 403 password reset required  Req 7.7 / 8.2
{ "error": "password_reset_required" }
// 429 rate limited  Req 7.9
{ "error": "too_many_attempts", "retry_after": 900 }
```

**`POST /api/password`**

```jsonc
// request (valid authenticated context, even while must_reset) Req 8.3
{ "new_password": "MyN3wPassword" }
// 200
{ "status": "password_changed" }
// 400 rule violation  Req 8.6
{ "error": "weak_password", "detail": "min 12 chars, at least one letter and one digit" }
```

**`POST /api/rules` / `PUT /api/rules/{id}`**

```jsonc
// request
{
  "name": "Stop dev nightly",
  "action": "stop",                       // start | stop  (exactly one) Req 1.4
  "tag_selector": { "env": "dev" },        // 1..50 pairs   Req 5.1
  "schedule_type": "preset",               // preset | cron Req 1.3
  "preset": "weekdays",                    // everyday | weekdays | days_of_week | days_of_month
  "days": ["MON","WED","FRI"],             // subset when days_of_week / days_of_month
  "time": "20:00",                         // HH:MM, hour 0-23 minute 0-59 Req 1.4
  "timezone": "Europe/Madrid",             // IANA Req 1.4 / 1.8
  "exceptions": ["2025-12-25"],            // 0..366 valid dates Req 1.5
  "cron_expr": null,                       // required when schedule_type=cron Req 1.3/1.9
  "enabled": true
}
// 201 create
{ "rule_id": "9f1c...", "scheduler_name": "finops-9f1c..." }
// 400 validation  Req 1.8 / 1.9 / 1.10
{ "error": "validation_error", "field": "timezone", "detail": "unrecognized IANA timezone" }
// 404 on edit of missing rule  Req 1.12
{ "error": "rule_not_found" }
// 502 schedule provisioning failed on create  Req 2.2
{ "error": "schedule_provisioning_failed" }
```

**`POST /api/actions`** (manual)

```jsonc
// request
{ "action": "start", "tag_selector": { "env": "dev" } }  // Req 4.1/4.2/4.6
// 200
{ "status": "ok", "affected": [ {"instance_id":"i-abc","result":"started"} ] }
// 200 no matches  Req 4.4
{ "status": "no_instances_matched", "affected": [] }
// 400 invalid input  Req 4.6
{ "error": "validation_error", "detail": "action must be start or stop" }
// 502 partial/total failure  Req 4.5
{ "error": "action_failed", "affected": [ {"instance_id":"i-abc","result":"failed","error":"..."} ] }
```

**`GET /api/history`**

```jsonc
// 200 (most recent first) Req 6.4 / 6.7
{ "events": [ { "event_id":"...", "timestamp":"...", "trigger":"scheduled", "action":"stop",
                "instances":[{"instance_id":"i-abc","result":"stopped"}], "actor":"scheduler" } ] }
```

Unhandled REST errors are caught by `router.py` and returned as a generic `500 {"error":"internal_error"}` with no internal detail leaked (Req 10.7).

## Data Models

### DynamoDB Tables

All tables use on-demand (pay-per-request) billing for scale-to-zero cost.

**`rules` table** — PK `rule_id` (String, UUID)

| Attribute | Type | Notes |
|-----------|------|-------|
| `rule_id` | S | UUID, partition key |
| `name` | S | Human label |
| `action` | S | `start` \| `stop` |
| `tag_selector` | M | map of tag key → value (1..50) |
| `schedule_type` | S | `preset` \| `cron` |
| `preset` | S | `everyday` \| `weekdays` \| `days_of_week` \| `days_of_month` (when preset) |
| `days` | L | weekday tokens or month-day integers (when applicable) |
| `time` | S | `HH:MM` |
| `timezone` | S | IANA identifier |
| `exceptions` | L | list of `YYYY-MM-DD` strings (0..366) |
| `cron_expr` | S | Custom_Cron (when `schedule_type=cron`) |
| `enabled` | BOOL | rule active flag |
| `scheduler_name` | S | name of the backing EventBridge schedule |
| `created_at` | S | ISO-8601 |
| `updated_at` | S | ISO-8601 |

**`history` table** — PK `event_id` (String)

| Attribute | Type | Notes |
|-----------|------|-------|
| `event_id` | S | UUID, partition key |
| `timestamp` | S | ISO-8601 event time |
| `trigger` | S | `manual` \| `scheduled` |
| `action` | S | `start` \| `stop` |
| `tag_selector` | M | selector used |
| `instances` | L | list of `{instance_id, result, error?}` (`result` ∈ started/stopped/failed/skipped/none) |
| `actor` | S | username or `scheduler` |
| `rule_id` | S | present for scheduled events |
| `ttl` | N | epoch seconds = created_at + `history_ttl_days` × 86400 (Req 6.2) |

DynamoDB TTL is enabled on the `ttl` attribute (Req 6.3, 11.2). History listing is ordered most-recent-first (Req 6.4); the query design uses a GSI keyed by a constant partition value plus `timestamp` sort key (descending) so recency ordering does not require a full scan.

**`config` table** — PK `key` (String)

| Attribute | Type | Notes |
|-----------|------|-------|
| `key` | S | config key, partition key |
| `value` | (varies) | config value; includes `history_ttl_days` and login-attempt tracking |

Login attempt/lockout state (Req 7.9) is tracked here keyed per username with a short-lived counter and window.

### Domain Models (in-memory)

```python
@dataclass
class Rule:
    rule_id: str
    name: str
    action: Literal["start", "stop"]
    tag_selector: dict[str, str]
    schedule_type: Literal["preset", "cron"]
    preset: Optional[str]
    days: list          # [] unless days_of_week / days_of_month
    time: str           # "HH:MM"
    timezone: str       # IANA
    exceptions: list[str]  # ["YYYY-MM-DD", ...]
    cron_expr: Optional[str]
    enabled: bool
    scheduler_name: str

@dataclass
class ActionResult:
    instance_id: str
    result: Literal["started", "stopped", "failed", "skipped", "none"]
    error: Optional[str] = None

@dataclass
class HistoryEvent:
    event_id: str
    timestamp: str
    trigger: Literal["manual", "scheduled"]
    action: Literal["start", "stop"]
    tag_selector: dict[str, str]
    instances: list[ActionResult]
    actor: str
    ttl: int
    rule_id: Optional[str] = None
```

### Auth Secret Shape

```jsonc
{
  "username": "ops",
  "password_hash": "$2b$...",     // bcrypt via passlib
  "jwt_signing_key": "<random>",  // HS256 key
  "must_reset": true              // true after Terraform bootstrap, false after first change
}
```

## Scheduling Design

### One Schedule Per Rule

Each `Rule` is backed by exactly one EventBridge Scheduler schedule (Req 2.1), named deterministically (`finops-<rule_id>`) and stored on the rule as `scheduler_name`. The schedule targets the `Compute_Lambda` with a fixed payload (Req 2.8):

```json
{ "source": "scheduler", "rule_id": "<rule_id>" }
```

EventBridge Scheduler is configured with `ScheduleExpressionTimezone` set to the rule's IANA timezone (Req 2.3), so triggers fire at local wall-clock time with no timezone math in our code and no per-minute polling Lambda.

Lifecycle coupling:
- **Create** (Req 2.1, 2.2): validate → provision schedule → persist rule. If provisioning fails, the rule is *not* persisted as active and an error is returned. Provision-before-persist ordering guarantees we never have an active rule without a schedule.
- **Edit** (Req 2.5): update the schedule so its expression and timezone match; DynamoDB update follows. Convergence target ≤ 60s (an EventBridge Scheduler update is synchronous, well within this bound).
- **Delete** (Req 2.6, 2.7): delete the schedule then the rule. A missing schedule on delete is treated as success (idempotent delete) — `ResourceNotFoundException` is swallowed.

### Preset → Cron Translation

EventBridge Scheduler cron format: `cron(minute hour day-of-month month day-of-week year)`. Note the mutually-exclusive `?` in either day-of-month or day-of-week.

| Preset | Input | Cron |
|--------|-------|------|
| everyday | 20:00 | `cron(0 20 * * ? *)` |
| weekdays (Mon–Fri) | 08:00 | `cron(0 8 ? * MON-FRI *)` |
| days_of_week | [MON,WED,FRI] @ 19:00 | `cron(0 19 ? * MON,WED,FRI *)` |
| days_of_month | [1,15] @ 23:00 | `cron(0 23 1,15 * ? *)` |
| custom | user `cron_expr` | passed through verbatim after validation |

The translation lives in `domain/schedule.py` as a pure function `preset_to_cron(rule) -> str`. `time` is split into `minute`/`hour`; the day fields are populated per the table with the complementary field set to `?`. Custom-mode expressions are validated (structure + field ranges) before acceptance (Req 1.9).

### Exception Handling

Cron cannot express arbitrary excluded dates, so exceptions are enforced **at execution time**, not in the schedule:

```mermaid
flowchart TD
    Inv[Scheduler_Invocation rule_id] --> Load{Load rule within 10s?}
    Load -->|timeout/error| Fail[Record failed outcome]
    Load -->|missing| Skip1[Record skipped]
    Load -->|ok| Today[Compute today in rule.timezone]
    Today --> Exc{today in rule.exceptions?}
    Exc -->|yes| Skip2[Record skipped, no action]
    Exc -->|no| Resolve[Resolve instances by tag_selector]
    Resolve --> Match{any matches?}
    Match -->|no| None[Record no-instances-affected]
    Match -->|yes| Act[start/stop per instance]
    Act --> Record[Record per-instance outcomes]
```

The "current date" is computed in the rule's timezone (Req 3.2). Days-of-month values that don't occur in a given month simply never fire because EventBridge Scheduler won't match them (Req 1.11) — no special handling needed on our side.

## Authentication Design

### Login and JWT

```mermaid
sequenceDiagram
    participant UI as Web_UI
    participant L as Compute_Lambda
    participant SM as Auth_Secret

    UI->>L: POST /api/login {username,password}
    L->>L: check rate-limit (5 fails / 15 min)
    alt locked out
        L-->>UI: 429 too_many_attempts
    else
        L->>SM: GetSecretValue
        L->>L: bcrypt verify
        alt invalid
            L->>L: increment fail counter
            L-->>UI: 401 invalid_credentials (no user disclosure)
        else must_reset == true
            L-->>UI: 403 password_reset_required
        else valid
            L->>L: issue HS256 JWT exp 5-60 min
            L-->>UI: 200 {token, expires_in}
        end
    end
```

- **Token** (Req 7.2, 7.3): HS256, signed with `jwt_signing_key`, `exp` claim between 5 and 60 minutes from issuance (default 15 min).
- **Middleware** (Req 7.5, 7.6, 7.8): every `/api/*` route except `POST /api/login` and `GET /api/health` requires a valid, unexpired token; missing/invalid/expired → 401 and the operation is not processed. A token whose `exp` is in the past is treated as expired.
- **No user disclosure** (Req 7.4): invalid username and invalid password produce the identical `invalid_credentials` response.
- **Rate limiting** (Req 7.9): per-username counter in `config`. On the 5th consecutive failure within a 15-minute window, further attempts are rejected with 429 for a 15-minute lockout.

### `must_reset` Bootstrap (Design Rationale)

**Problem**: Terraform cannot bcrypt-hash a password natively, and we do not want the initial plaintext to be a permanent credential.

**Chosen approach**: Terraform generates a random initial password and a signing key (`random_password` / `random_bytes`) and writes the secret with `must_reset = true` (Req 8.1). The Lambda enforces the reset on first use:

- While `must_reset` is true, every protected endpoint **except** `POST /api/password` is rejected with "password change required" (Req 8.2). Normal login is refused with 403 `password_reset_required` (Req 7.7).
- `POST /api/password` requires a valid authenticated context (Req 8.3), validates the new password (≥ 12 chars, ≥ 1 letter and ≥ 1 digit — Req 8.6), rehashes with bcrypt, rewrites the secret (Req 8.4), and sets `must_reset = false` (Req 8.5).

**Tradeoff vs. alternatives**: A bootstrap Lambda or `null_resource` could hash the password at apply time, avoiding any temporary plaintext, but adds apply-time compute, ordering complexity, and a custom provisioner dependency. The `must_reset` flag keeps the module pure-declarative at the cost of a short-lived temporary password that is guaranteed to be rotated before the tool is usable. This tradeoff is documented for module consumers.

### Auth Secret Resource Policy (Req 9)

Terraform attaches a resource policy to `Auth_Secret` that:
- **Allows** `secretsmanager:GetSecretValue` (and the put needed for password change) to exactly one principal: the Lambda execution role (Req 9.1, 9.4).
- **Explicitly Denies** all read and management actions to every principal that is not the Lambda role (Req 9.2), so any other principal gets access-denied and the value stays unexposed (Req 9.3).

## Network Design

### Private Exposure

```mermaid
graph LR
    subgraph VPC
        SN[Provided subnet_ids 1..6]
        VPCE[Interface Endpoint execute-api SG 443 from internal CIDR]
    end
    R53[Route53 Private Hosted Zone] -->|alias finops-scheduler.domain.com| VPCE
    ACM[ACM regional cert] -.TLS.-> CD[Custom Domain PRIVATE]
    CD -->|domain name access association| VPCE
    VPCE --> APIGW[API Gateway REST PRIVATE]
    APIGW -->|resource policy Allow only aws:SourceVpce, Deny rest| Lambda[Compute_Lambda]
```

- **PRIVATE REST API** (Req 12.1): `endpoint_configuration.types = ["PRIVATE"]`, Lambda proxy integration.
- **VPC Interface Endpoint** (Req 12.2): `com.amazonaws.<region>.execute-api` in the provided `subnet_ids` (1..6), SG allowing 443 from the internal CIDR.
- **Resource policy** (Req 12.3, 12.4): `Allow` invoke when `aws:SourceVpce` equals the endpoint id; `Deny` when it does not. Explicit deny guarantees no path other than the endpoint can invoke.
- **Custom domain + Route53** (Req 12.5): regional ACM cert for `finops-scheduler.domain.com`; a private hosted zone (associated with the VPC) holds an alias record to the endpoint.
- **Domain name access association** (Req 12.6): binds the private custom domain to the VPC endpoint so the friendly hostname routes through it.
- **Inputs** (Req 12.7, 12.8): `vpc_id` and `subnet_ids` are existing resources supplied by the consumer (the module does not create the VPC/subnets); validation fails if `vpc_id` is empty or `subnet_ids` count is outside 1..6. VPN / Direct Connect is assumed to already exist.

**Design rationale (custom domain + access association)**: A PRIVATE API's default invoke URL is not friendly and, without an access association, a custom domain won't route over the endpoint. Binding the private custom domain to the VPC endpoint gives operators a stable hostname while preserving zero public exposure. The tradeoff: the association is specific to the region/endpoint, and the friendly name only resolves where the private hosted zone applies (i.e., over VPN/Direct Connect), which motivates the bastion caveat below.

### Optional Bastion (Req 13)

- `enable_bastion_access` boolean input, default `false` (Req 13.1); non-boolean fails validation (Req 13.5); when false, no bastion is created (Req 13.4).
- When true (Req 13.2, 13.3): a `t4g.nano` Amazon Linux 2023 arm64 instance in a private subnet, **no public IP**, with an instance profile granting SSM Session Manager, and an SG allowing egress 443 to the VPC endpoint.
- **Access pattern**: SSM Port Forwarding via `AWS-StartPortForwardingSessionToRemoteHost` from the bastion to the endpoint DNS on 443 → `localhost:8443`.
- **Caveat (documented)**: reaching the UI through the bastion means the friendly `finops-scheduler.domain.com` does **not** resolve natively (you hit `localhost:8443`, so you use that or an `/etc/hosts` entry). Over VPN/Direct Connect with the Route53 private zone, the friendly name resolves directly.

## IaC Design

### Module Layout (flat, at repo root — Req 14.1)

```
terraform-aws-finops-scheduler/
├── versions.tf        # required_version ">= 1.16, < 2.0"; aws + random pinned (min incl / max excl)
├── variables.tf       # vpc_id, subnet_ids, history_ttl_days, enable_bastion_access, domain, ...
├── main.tf            # wiring + locals
├── outputs.tf         # api url, custom domain, secret arn, scheduler group, bastion id
├── compute.tf         # Lambda + IAM role (least privilege)
├── data.tf            # DynamoDB rules / history / config (+ TTL, GSI)
├── secrets.tf         # Secrets Manager secret + resource policy + random bootstrap
├── scheduler.tf       # EventBridge Scheduler group / permissions
├── network.tf         # API GW PRIVATE, VPCE, ACM, custom domain, access association, Route53
├── bastion.tf         # count = enable_bastion_access ? 1 : 0
├── .tflint.hcl        # tflint config
├── terragrunt.hcl     # root scaffold entry (Req 14.5)
├── .boilerplate/
│   ├── boilerplate.yml
│   └── terragrunt.hcl
└── examples/
    └── complete/
        └── terragrunt.hcl   # references module + all required inputs (Req 14.7)
```

- **Version constraints** (Req 14.2, 14.3, 14.4): `required_version = ">= 1.16, < 2.0"`; both `aws` and `random` providers pinned with an inclusive minimum and exclusive upper bound. A missing provider constraint fails init.
- **Terragrunt scaffold** (Req 14.5, 14.6): `.boilerplate/boilerplate.yml` + root `terragrunt.hcl` processable by `terragrunt scaffold` without error.
- **Terragrunt version** (Req 14.8): document `">= 1.1, < 2.0"`.

### Least-Privilege Lambda IAM

The execution role grants exactly what the runtime needs:
- EC2: `Describe*` (tag resolution), `StartInstances`, `StopInstances`.
- DynamoDB: item actions scoped per-table ARN (`rules`, `history`, `config`) and the history GSI.
- EventBridge Scheduler: `CreateSchedule`, `UpdateSchedule`, `DeleteSchedule`, `GetSchedule` (scoped to the scheduler group).
- Secrets Manager: `GetSecretValue`, `PutSecretValue` on the `Auth_Secret` ARN only.
- CloudWatch Logs for the function's log group.

## CI/CD Design

### PR Gate — `.github/workflows/pr-checks.yml` (Req 15.1, 15.2, 15.3, 15.7)

Trigger: pull request → `main`. Steps:
1. `terraform fmt -check`
2. `terraform validate`
3. `tflint`
4. Build the Lambda deployment package: build the frontend (`vite build`), copy the bundle into `static/`, then zip the Python + assets.

All four are required checks; any failure reports a blocking status (Req 15.2), all passing reports success (Req 15.3). **Unit tests are intentionally excluded from the gate** (Req 15.7) — they run separately and do not block merges.

### Release — `.github/workflows/release.yml` (Req 15.4, 15.5, 15.6)

Trigger: push to `main`. Steps:
1. Derive a semantic version and create a git tag `vX.Y.Z` (Req 15.4).
2. Create a GitHub Release for the tag so the public Terraform Registry indexes the module as `terraform-aws-finops-scheduler` (Req 15.5). Repo is public and named accordingly.
3. If release publication fails, report a failing status (Req 15.6).

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

These properties target the pure and mockable logic in `domain/`, `services/`, `auth/`, and `router.py`. Infrastructure-shaped criteria (Req 9 policy content, 12, 13, 14, 15 and the pure-config parts of 6/11) are validated with `terraform validate`/plan assertions, `tflint`, and workflow checks rather than property tests — see Testing Strategy.

### Property 1: Rule validation accepts valid rules and rejects a single invalid field naming it

*For any* rule where every field is valid (action ∈ {start, stop}; hour 0–23; minute 0–59; a recognized IANA timezone; a supported preset with a non-empty weekday subset of the 7 days or a non-empty day-of-month subset of 1–31; and 0–366 valid `YYYY-MM-DD` exceptions), validation SHALL accept it; and *for any* such rule perturbed on exactly one field to be missing or out of range, validation SHALL reject it, leave the Rules_Table unmodified, and identify the offending field.

**Validates: Requirements 1.2, 1.4, 1.5, 1.10**

### Property 2: Tag selector size bounds

*For any* tag selector, validation SHALL accept it if and only if it contains between 1 and 50 key/value pairs inclusive.

**Validates: Requirements 5.1**

### Property 3: Timezone validity gate

*For any* string, rule create/edit and schedule provisioning SHALL be accepted only if the string is a valid IANA timezone identifier; otherwise the operation SHALL be rejected with a timezone error and the Rules_Table left unmodified.

**Validates: Requirements 1.8, 2.4**

### Property 4: Custom cron validity gate

*For any* expression supplied in custom mode, the rule SHALL be accepted only if the expression is a valid cron expression; otherwise it SHALL be rejected with a cron error and the Rules_Table left unmodified.

**Validates: Requirements 1.3, 1.9**

### Property 5: Rule CRUD round-trip and not-found

*For any* valid rule, creating it then reading it back SHALL return an equivalent rule with a non-empty identifier; editing it with a valid change then reading it back SHALL reflect the change; deleting it then reading it back SHALL report absence; and *for any* identifier not present in the Rules_Table, edit or delete SHALL be rejected as not-found with the table left unmodified.

**Validates: Requirements 1.1, 1.6, 1.7, 1.12**

### Property 6: Preset-to-cron translation correctness

*For any* rule preset and valid parameters, `preset_to_cron` SHALL produce a cron expression that (a) uses the rule's minute and hour, (b) sets exactly one of day-of-month / day-of-week to `?`, and (c) enumerates exactly the configured weekday tokens or month-day values (everyday → `* … ?`; weekdays → `? … MON-FRI`; days_of_week → the given weekday set; days_of_month → the given day set).

**Validates: Requirements 1.11, 2.3**

### Property 7: Schedule mirrors its rule

*For any* rule, the backing EventBridge Scheduler schedule SHALL, on create and on edit, carry the rule's translated cron expression, the rule's IANA timezone, and a target input equal to `{"source":"scheduler","rule_id":<rule_id>}`; and on delete the schedule SHALL be removed. Exactly one schedule SHALL exist per rule.

**Validates: Requirements 2.1, 2.3, 2.5, 2.6, 2.8**

### Property 8: Provisioning failure does not create an active rule

*For any* rule creation in which schedule provisioning fails, the rule SHALL NOT be persisted as active and an error indicating provisioning failure SHALL be returned.

**Validates: Requirements 2.2**

### Property 9: Delete is idempotent w.r.t. a missing schedule

*For any* rule deletion where the corresponding schedule is already absent, the rule deletion SHALL still complete successfully without returning an error.

**Validates: Requirements 2.7**

### Property 10: Exception dates are skipped in the rule's timezone

*For any* rule whose current date in the rule's timezone appears in its exception list, a scheduled invocation SHALL skip the action, invoke no start/stop, and record a skipped outcome.

**Validates: Requirements 3.2**

### Property 11: Missing rule at execution is skipped

*For any* scheduler invocation whose referenced rule does not exist at execution time, the executor SHALL record a skipped outcome and invoke no start/stop.

**Validates: Requirements 3.9**

### Property 12: Tag selector matches exactly the superset instances

*For any* EC2 inventory and any tag selector, resolution SHALL return exactly the set of instances whose tags include every key/value pair in the selector (AND semantics), and no others.

**Validates: Requirements 3.3, 5.2**

### Property 13: No-match records a none-affected outcome

*For any* action (scheduled or manual) whose selector matches no instances, the system SHALL invoke no start/stop and record an outcome indicating that no instances were affected (and, for manual actions, return a success response indicating no matches).

**Validates: Requirements 3.4, 4.4, 5.3**

### Property 14: Action invokes the provider on exactly the matched instances

*For any* matched instance set and resolved action, a start action SHALL invoke start on exactly those instance identifiers and a stop action SHALL invoke stop on exactly those identifiers, for both scheduled and manual triggers.

**Validates: Requirements 3.5, 3.6, 4.1, 4.2**

### Property 15: Per-instance outcomes are recorded and summarized

*For any* executed action over a matched instance set, the history record SHALL contain exactly one result entry per affected instance, and a manual action's response SHALL summarize exactly those affected instances.

**Validates: Requirements 3.7, 4.3**

### Property 16: Per-instance errors are isolated

*For any* action where an arbitrary subset of instances errors, the system SHALL record a failed outcome with error detail for each erroring instance while still processing and recording outcomes for the remaining instances (and, for manual actions, return an error response).

**Validates: Requirements 3.8, 4.5**

### Property 17: Manual request input validation

*For any* `POST /api/actions` request that omits the action or the tag selector, or supplies an action other than start or stop, the request SHALL be rejected with a validation error.

**Validates: Requirements 4.6**

### Property 18: History TTL computation

*For any* record creation time and any `history_ttl_days` in 1–365, the written history record SHALL include a `ttl` attribute equal to the creation epoch (seconds) plus `history_ttl_days × 86400`.

**Validates: Requirements 6.1, 6.2**

### Property 19: History is returned most-recent-first

*For any* set of history records, the history listing SHALL return them ordered by timestamp from most recent to least recent.

**Validates: Requirements 6.4**

### Property 20: Persistence retries up to three times then errors

*For any* sequence of transient DynamoDB failures on a read or write, the operation SHALL succeed if a success occurs within 3 attempts, otherwise return a persistence error; the total number of attempts SHALL never exceed 3 and the affected record SHALL be left unmodified on failure.

**Validates: Requirements 11.5**

### Property 21: JWT issue/validate round-trip with bounded expiry

*For any* valid credentials, login SHALL issue an HS256 token that validates against the signing key with a subject matching the user, and the token's `exp − iat` SHALL fall between 5 and 60 minutes.

**Validates: Requirements 7.2, 7.3**

### Property 22: Invalid, missing, or expired tokens are rejected without processing

*For any* protected request presenting a missing, tampered/invalid, or past-`exp` token, the middleware SHALL reject it and SHALL NOT process the requested operation.

**Validates: Requirements 7.5, 7.6, 7.8**

### Property 23: Credential failure is indistinguishable and yields no token

*For any* invalid-username case and *for any* invalid-password case, login SHALL return the identical `invalid_credentials` response body without disclosing which was wrong and SHALL NOT issue a token.

**Validates: Requirements 7.4**

### Property 24: Login refused while reset is required

*For any* valid credentials presented while `must_reset` is true, login SHALL be refused with a password-reset-required response and SHALL NOT issue a token.

**Validates: Requirements 7.7**

### Property 25: Lockout after five failures within the window

*For any* username, after 5 consecutive failed login attempts within a 15-minute window, further attempts SHALL be rejected with a rate-limit response for a 15-minute lockout period.

**Validates: Requirements 7.9**

### Property 26: Reset gating allows only the password endpoint

*For any* protected endpoint other than `POST /api/password`, while `must_reset` is true the request SHALL be rejected with a password-change-required response; `POST /api/password` (with a valid authenticated context) SHALL proceed.

**Validates: Requirements 8.2**

### Property 27: Password change round-trip clears the reset flag

*For any* new password satisfying the rules, a password change SHALL rewrite the secret with a hash that verifies against that password and SHALL set `must_reset` to false.

**Validates: Requirements 8.4, 8.5**

### Property 28: Weak passwords are rejected without change

*For any* candidate password shorter than 12 characters, or lacking at least one letter, or lacking at least one digit, the password change SHALL be rejected with the unmet rule and the secret SHALL be left unmodified.

**Validates: Requirements 8.6**

### Property 29: Invocation dispatch classification

*For any* invocation event, dispatch SHALL classify it as HTTP when it carries `httpMethod`/`requestContext`, as scheduler when its payload is `{"source":"scheduler", ...}`, and otherwise reject it with an error outcome without routing it; HTTP events route to the REST handler and scheduler events route to the scheduled-execution handler.

**Validates: Requirements 10.1, 10.5, 10.6**

### Property 30: HTTP request routing and SPA fallback

*For any* HTTP request, a path under `/api/` SHALL route to the REST handler; a path matching a bundled static asset SHALL return that asset with its content type; and any other path SHALL return `index.html` with an HTML content type.

**Validates: Requirements 10.2, 10.3, 10.4**

### Property 31: Unhandled REST errors are masked

*For any* REST handler that raises an unhandled error, the response SHALL be a generic error that does not expose internal error detail.

**Validates: Requirements 10.7**

## Error Handling

Errors are handled at the layer that owns the concern and normalized into safe HTTP responses at `router.py`.

- **Input validation** (`domain/rules.py`, request parsing): reject with `400 validation_error` naming the offending field; no writes occur (Req 1.8, 1.9, 1.10, 4.6, 8.6).
- **Not found** (`rules_repo`): edit/delete of a missing rule → `404 rule_not_found`, table unmodified (Req 1.12).
- **Schedule provisioning failure** (`scheduler_service`): on create, roll back / do not persist active, return `502 schedule_provisioning_failed` (Req 2.2). Missing schedule on delete is swallowed (Req 2.7).
- **Per-instance action errors** (`ec2_service`): captured inline as `ActionResult(result="failed", error=...)`; processing continues for other instances; manual actions surface an aggregate error response (Req 3.8, 4.5).
- **Tag query / describe failure** (`ec2_service`): record a failed outcome and return an error response (Req 5.4).
- **Scheduled load timeout / rule missing**: a load not completing within 10s records a failed outcome (Req 3.1); a missing rule records skipped (Req 3.9).
- **Persistence failures** (`dynamo.py`): retry up to 3 attempts, then return a persistence error leaving the record unmodified (Req 11.5); a history write failure returns a history-write error (Req 6.8).
- **Auth failures**: `401 invalid_credentials` (indistinguishable, Req 7.4), `401` for missing/invalid/expired tokens (Req 7.6), `403 password_reset_required` (Req 7.7), `429 too_many_attempts` (Req 7.9).
- **Unhandled REST errors**: caught at the router boundary and returned as a generic `500 internal_error` with no internal detail leaked (Req 10.7).
- **Unknown invocation**: neither HTTP nor scheduler shape → error outcome, not routed (Req 10.6).

## Testing Strategy

A dual approach: property-based tests for the pure/mockable logic (universal coverage) and example/integration/smoke tests for infrastructure, wiring, and external-service behavior.

### Property-Based Testing (backend)

- **Library**: [Hypothesis](https://hypothesis.readthedocs.io/) with `pytest`. AWS calls are faked with [moto](https://docs.getmoto.org/) or mocked; we do not implement PBT from scratch.
- **Iterations**: each property test runs a minimum of 100 examples (`@settings(max_examples=100)` or higher).
- **Traceability tag**: every property test carries a comment of the form
  `# Feature: aws-finops-scheduler, Property {number}: {property_text}`.
- **Coverage**: Properties 1–31 above, one property-based test per property. Generators cover boundaries called out in the properties (weekday/month-day subsets, exception-list sizes 0/366, selector sizes 1/50, past-`exp` tokens, transient-failure sequences of length 0..4, etc.).
- **Where PBT applies**: `domain/rules.py`, `domain/schedule.py` (preset→cron, tz, exceptions), `domain/history.py` (TTL), `services/ec2_service.py` (tag matching + action fan-out with a mocked provider), `services/scheduler_service.py` (schedule-mirrors-rule with mocked Scheduler), `auth/jwt.py`, `auth/secrets.py` (hash/verify), and `router.py` (dispatch/routing/error-masking).

### Example / Unit Tests (backend)

Concrete cases that don't benefit from randomization: empty-history returns `[]` (Req 6.7), unauthenticated `POST /api/password` rejected (Req 8.3), health/login allowlist (Req 7.5), repos target the configured table names (Req 11.3, 11.4). Kept intentionally lean — property tests carry the input-space coverage.

### Integration / Mock Tests (backend)

For external-service behavior that doesn't vary meaningfully with input, 1–3 representative examples: scheduled load timeout/error → failed outcome (Req 3.1), tag-query failure (Req 5.4), history-write failure (Req 6.8), and optionally an assume-other-role GetSecretValue denial (Req 9.3).

### Frontend Tests

[Vitest](https://vitest.dev/) + React Testing Library. Focus on the ScheduleBuilder (preset/custom toggling, exception management, produced payload shape) and `api/client.ts` (JWT attachment, 401 → login, password-reset flow). UI rendering uses component/snapshot tests rather than PBT.

### Infrastructure Tests (Terraform)

`terraform fmt -check`, `terraform validate`, and `tflint` in CI, plus plan-assertion checks for infra-shaped criteria (PBT is **not** appropriate for IaC):
- 3 tables provisioned; TTL on `history.ttl`; default 90 (Req 6.3, 11.1, 11.2).
- `history_ttl_days` variable validation 1–365 (Req 6.5, 6.6).
- Secret resource policy: single Allow principal, explicit Deny for the rest (Req 9.1, 9.2, 9.4).
- REST API PRIVATE; VPCE for execute-api; subnet count 1–6; Allow-only/Deny resource policy; custom domain + Route53 + ACM + access association; `vpc_id`/`subnet_ids` validation (Req 12.*).
- Bastion conditional resources and specs; non-boolean rejected (Req 13.*).
- Module layout, version constraints, Terragrunt scaffold and examples (Req 14.*).

### CI/CD Verification

Assert `pr-checks.yml` runs fmt/validate/tflint/build as required blocking checks and excludes unit tests (Req 15.1, 15.2, 15.3, 15.7); assert `release.yml` performs semantic tagging and GitHub Release publication with failure reporting (Req 15.4, 15.5, 15.6).

## Requirements Traceability

| Requirement | Components / Design Decisions |
|-------------|-------------------------------|
| 1. Schedule Rule Management | `domain/rules.py` (validation), `domain/schedule.py`, `repositories/rules_repo.py`, `router.py` (`/api/rules*`), `ScheduleBuilder`; Properties 1–6 |
| 2. EventBridge Scheduler per Rule | `services/scheduler_service.py`, `domain/schedule.py` (preset→cron), `scheduler.tf`; provision-before-persist; Properties 6–9 |
| 3. Scheduled Action Execution | `handler.py` (scheduler dispatch), `domain/schedule.py` (exception eval), `services/ec2_service.py`, `history_repo.py`; Properties 10–16 |
| 4. Manual Start/Stop | `router.py` (`POST /api/actions`), `services/ec2_service.py`, `history_repo.py`; Properties 13–17 |
| 5. EC2 Selection by Tags | `services/ec2_service.py` (`resolve`), `ResourceProvider` abstraction; Properties 2, 12, 13 |
| 6. Action History with TTL | `domain/history.py` (TTL), `history_repo.py` (recency GSI), `data.tf` (TTL), `history_ttl_days` var; Properties 18, 19 |
| 7. Auth and JWT Sessions | `auth/jwt.py`, `auth/secrets.py`, `router.py` middleware, `config` (rate-limit); Properties 21–25 |
| 8. Initial Password / Change | `secrets.tf` (`random_password`, `must_reset=true`), `auth/secrets.py`, `router.py` gating; Properties 26–28; must_reset bootstrap rationale |
| 9. Secret Access Restriction | `secrets.tf` (resource policy: single Allow + explicit Deny); Terraform plan assertions |
| 10. Single Lambda API + SPA | `handler.py` (dispatch), `router.py` (routing + SPA fallback + error masking), `static/`; Properties 29–31 |
| 11. DynamoDB State Tables | `data.tf` (3 tables + TTL + GSI), `repositories/dynamo.py` (retry×3); Property 20 |
| 12. Private Network Exposure | `network.tf` (PRIVATE API GW, VPCE, resource policy, ACM, custom domain, access association, Route53), `vpc_id`/`subnet_ids` vars; plan assertions; custom-domain + access-association rationale |
| 13. Optional Bastion | `bastion.tf` (`count = enable_bastion_access ? 1 : 0`, t4g.nano AL2023 arm64, SSM profile); plan assertions; SSM port-forwarding + friendly-name caveat |
| 14. Reusable Module + Terragrunt | flat root layout, `versions.tf`, `.boilerplate/`, `examples/complete/`; scaffold + validate checks |
| 15. CI/CD Gate + Registry | `.github/workflows/pr-checks.yml`, `.github/workflows/release.yml`; required-check + release verification |
