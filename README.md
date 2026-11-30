# AWS-FinOps-Scheduler

[![Terraform Registry](https://img.shields.io/badge/terraform%20registry-LucianoLoyola%2Ffinops--scheduler%2Faws-7B42BC?logo=terraform)](https://registry.terraform.io/modules/LucianoLoyola/finops-scheduler/aws/latest)
[![Release](https://img.shields.io/github/v/release/LucianoLoyola/terraform-aws-finops-scheduler)](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/releases)
[![License](https://img.shields.io/github/license/LucianoLoyola/terraform-aws-finops-scheduler)](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/blob/main/LICENSE)

Low-cost, serverless tool to schedule and manually trigger **start/stop of
Amazon EC2 instances**, with a private web UI, its own authentication, and
complex recurrence rules. It is deployed **once per AWS account** as a reusable
Terraform module (consumable via Terragrunt) and runs entirely on scale-to-zero
components (Lambda + DynamoDB on-demand + EventBridge Scheduler + a single VPC
interface endpoint).

The MVP targets EC2; the backend's `services/` layer is abstracted around a
*resource provider* so RDS/ECS/EKS/Beanstalk can be added later without
rewriting the core.

> Terraform Registry: [`LucianoLoyola/finops-scheduler/aws`](https://registry.terraform.io/modules/LucianoLoyola/finops-scheduler/aws/latest)

![Demo: login, rules and an EC2 instance stopped and started by schedule](https://raw.githubusercontent.com/LucianoLoyola/terraform-aws-finops-scheduler/main/docs/images/demo.gif)

## Features

- **Recurring rules by tag**: stop or start every instance matching a tag
  selector — every day, weekdays, specific days of the week or month, or a
  custom EventBridge cron — in any IANA timezone, with exception dates
  (holidays).
- **Manual actions**: start/stop matching instances on demand from the UI.
- **Audit history**: who/what/when and the per-instance result of every run,
  with automatic expiry (DynamoDB TTL).
- **Private by design**: private API Gateway behind a VPC interface endpoint;
  optional SSM bastion when there is no VPN.
- **Own authentication**: operator credential in Secrets Manager, JWT
  sessions, login lockout, forced password change on first login.
- **Scale-to-zero**: one Lambda, on-demand DynamoDB, EventBridge Scheduler.
- **Extensible**: a resource-provider abstraction ready for ECS, EKS, RDS and
  Elastic Beanstalk ([roadmap](#roadmap)).

| Rules with the schedule builder | Audit history |
|---|---|
| ![Rules](https://raw.githubusercontent.com/LucianoLoyola/terraform-aws-finops-scheduler/main/docs/images/rule-new.png) | ![History](https://raw.githubusercontent.com/LucianoLoyola/terraform-aws-finops-scheduler/main/docs/images/history.png) |

## Documentation

- [Setup runbook](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/blob/main/docs/RUNBOOK.md) — deploy, first login, access, teardown, troubleshooting.
- [User guide](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/blob/main/docs/USER_GUIDE.md) — every screen of the UI, with screenshots.
- [Local testing](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/blob/main/docs/LOCAL_TESTING.md) — run the whole stack locally at zero cost.
- [Contributing](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/blob/main/docs/CONTRIBUTING.md) · [Security policy](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/blob/main/SECURITY.md)

## Architecture

![AWS-FinOps-Scheduler architecture: operators reach a private API Gateway through an execute-api VPC interface endpoint (over VPN/Direct Connect or an optional SSM bastion); a single Lambda serves the API and UI, stores state in DynamoDB and Secrets Manager, and is invoked by EventBridge Scheduler to start or stop EC2 instances selected by tags](https://raw.githubusercontent.com/LucianoLoyola/terraform-aws-finops-scheduler/main/docs/images/architecture.png)

**Request path.** Operators reach the UI over VPN / Direct Connect, or through
the optional bastion with SSM Session Manager port forwarding, via the
`execute-api` VPC interface endpoint. The private REST API (with a private
custom domain in a Route53 private hosted zone and an ACM certificate) proxies
every request to the Lambda.

**Scheduled path.** Each rule is one EventBridge Scheduler schedule. At rule
time it invokes the Lambda, which loads the rule from DynamoDB, resolves the
EC2 instances matching the tag selector, starts or stops them, and records the
per-instance result in the history table (with TTL).

- **Single Lambda** (Python + boto3) serves the REST API under `/api/*`, serves
  the React SPA (with client-side route fallback to `index.html`), and is the
  target of EventBridge Scheduler (`{"source":"scheduler","rule_id":...}`).
- **Zero public exposure**: a PRIVATE API Gateway reachable only through the
  `execute-api` VPC interface endpoint, fronted by a private custom domain in a
  Route53 private hosted zone with a regional ACM certificate.
- **Auth**: username/password in Secrets Manager (bcrypt), HS256 JWT sessions,
  login rate limiting, and a forced first-login password reset. The secret's
  resource policy allows exactly the Lambda role and explicitly denies everyone
  else.

## Repository layout

```
.
├── *.tf                     # Terraform module (flat, at repo root)
├── .boilerplate/            # terragrunt scaffold (boilerplate.yml + template)
├── examples/complete/       # example Terragrunt consumption
├── backend/                 # Python Lambda (API + SPA + scheduler executor)
│   ├── handler.py router.py domain/ services/ repositories/ auth/ static/
│   └── tests/               # pytest + Hypothesis (property-based) + moto
├── frontend/                # React 19 + Vite 8 + TypeScript SPA
├── scripts/build.sh         # frontend build -> backend/static -> lambda.zip
├── docs/                    # runbook, user guide, local testing, images + diagram source
└── .github/workflows/       # pr-checks.yml (gate), tests.yml (informational), release.yml
```

## Prerequisites

- An **existing VPC** and **1–6 subnets** (the module does not create them).
- Connectivity to reach the private endpoint: a **VPN / Direct Connect**, or
  enable the optional **SSM bastion** (see below).
- An **existing Route53 private hosted zone** (associated with the VPC) for the
  friendly domain; supply `hosted_zone_id` (or `hosted_zone_name`).
- Tooling: **Terraform `>= 1.16, < 2.0`**, **Terragrunt `>= 1.1, < 2.0`**,
  **Node `>= 20`** and **Python `>= 3.11`** to build the Lambda package.

## Build the Lambda package

```bash
scripts/build.sh            # builds the SPA, vendors deps, emits .build/lambda.zip
```

The script builds the SPA into `backend/static/`, stages the Python backend with
its runtime dependencies, and produces `.build/lambda.zip`. Point the module's
`lambda_zip_path` at that artifact.

## Usage

```hcl
module "finops_scheduler" {
  source  = "LucianoLoyola/finops-scheduler/aws"
  version = "~> 0.1"

  vpc_id          = "vpc-0123456789abcdef0"
  subnet_ids      = ["subnet-aaa", "subnet-bbb"]
  domain_name     = "finops-scheduler.internal.example.com"
  hosted_zone_id  = "Z0123456789ABCDEFGHIJ"
  lambda_zip_path = "${path.root}/lambda.zip" # built with scripts/build.sh
}
```

See the [Setup runbook](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/blob/main/docs/RUNBOOK.md) for the full procedure.

## Deploy (Terragrunt)

Scaffold a live config from the module with `terragrunt scaffold`, or copy
`examples/complete/terragrunt.hcl`. Minimal inputs:

```hcl
terraform { source = "../../" }  # or the module's registry/git source

inputs = {
  vpc_id          = "vpc-0123456789abcdef0"
  subnet_ids      = ["subnet-aaa", "subnet-bbb"]
  internal_cidr   = "10.0.0.0/16"
  domain_name     = "finops-scheduler.example.com"
  hosted_zone_id  = "Z0123456789ABCDEFGHIJ"
  lambda_zip_path = "../../.build/lambda.zip"

  history_ttl_days      = 90
  enable_bastion_access = false
}
```

```bash
terragrunt init
terragrunt plan
terragrunt apply
```

### First login

Terraform seeds the operator credential with `must_reset = true`. The first
login is refused with `password_reset_required`; call `POST /api/password` with
a new password (≥ 12 chars, at least one letter and one digit) to set your own
credential — after which normal login issues a JWT.

## Inputs

| Variable | Type | Default | Description |
| --- | --- | --- | --- |
| `vpc_id` | string | — | Existing VPC id (required, non-empty). |
| `subnet_ids` | list(string) | — | 1–6 existing subnet ids for the endpoint/bastion. |
| `internal_cidr` | string | `10.0.0.0/8` | CIDR allowed to reach the endpoint on 443. |
| `domain_name` | string | `finops-scheduler.example.com` | Private custom domain. |
| `hosted_zone_id` | string | `""` | Route53 private zone id (or use `hosted_zone_name`). |
| `hosted_zone_name` | string | `""` | Route53 private zone name (alternative to id). |
| `history_ttl_days` | number | `90` | History retention (1–365) via DynamoDB TTL. |
| `enable_bastion_access` | bool | `false` | Provision the optional SSM bastion. |
| `lambda_zip_path` | string | `""` | Path to the built `lambda.zip` (from `scripts/build.sh`). |
| `lambda_memory_size` | number | `512` | Lambda memory (MB). |
| `lambda_timeout` | number | `30` | Lambda timeout (s). |
| `log_retention_days` | number | `30` | CloudWatch Logs retention. |
| `name_prefix` | string | `finops-scheduler` | Resource name prefix. |
| `region` | string | `""` | Region for building service names (defaults to provider). |
| `tags` | map(string) | `{}` | Extra tags merged onto resources. |
| `enable_secret_resource_policy` | bool | `true` | Restrict the auth secret to the Lambda role only. Set `false` in accounts without a separate admin/break-glass role (see the [runbook](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/blob/main/docs/RUNBOOK.md#choosing-enable_secret_resource_policy)). |

## Outputs

`api_invoke_url`, `custom_domain_name`, `custom_domain_regional_domain_name`,
`rest_api_id`, `vpc_endpoint_id`, `secret_arn`, `scheduler_group_name`,
`scheduler_role_arn`, `lambda_function_arn`, `lambda_function_name`,
`dynamodb_table_names`, `bastion_instance_id` (null when the bastion is
disabled).

## Access

### Over VPN / Direct Connect (recommended)

With the Route53 private zone reachable, browse to
`https://finops-scheduler.<domain>` directly — DNS resolves to the VPC
endpoint and the private custom domain serves the UI.

### Without VPN — optional SSM bastion

Set `enable_bastion_access = true` to provision a `t4g.nano` Amazon Linux 2023
(arm64) instance with no public IP and SSM Session Manager access. Reach the UI
via SSM port forwarding to the endpoint:

```bash
aws ssm start-session \
  --target <bastion_instance_id> \
  --document-name AWS-StartPortForwardingSessionToRemoteHost \
  --parameters '{"host":["<vpc-endpoint-dns>"],"portNumber":["443"],"localPortNumber":["8443"]}'
```

Then open `https://localhost:8443` with `Host: finops-scheduler.<domain>` (or an
`/etc/hosts` entry). Note: through the bastion the friendly hostname does not
resolve natively — that clean resolution is the VPN / Route53 path.

## Development

```bash
# Backend (Python)
cd backend && python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q                     # unit + property-based (Hypothesis) + moto

# Frontend (Node >= 20)
cd frontend && npm install --legacy-peer-deps
npm run build                 # emits into ../backend/static
npm test                      # Vitest + React Testing Library
```

## CI/CD

- **`pr-checks.yml`** (PR → `main`): `terraform fmt -check`, `terraform
  validate`, `tflint`, and a build of the Lambda package. These are the blocking
  merge gate; unit tests run separately and do not block merges.
- **`release.yml`** (push to `main`): semantic versioning (release-please)
  creates a `vX.Y.Z` tag and GitHub Release, which the public Terraform Registry
  indexes.

## Roadmap

The MVP manages **Amazon EC2**. Next, already visible (greyed out) in the UI:

- [ ] Amazon ECS (services' desired count)
- [ ] Amazon EKS (node groups)
- [ ] Amazon RDS / Aurora
- [ ] AWS Elastic Beanstalk
- [ ] Optional custom domain (`enable_custom_domain`), decoupled from the private endpoint
- [ ] Optional public exposure mode: SPA on a private S3 bucket + CloudFront (Origin Access Control) for teams without VPN; the private API stays the default

Ideas and requests: open a [feature request](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/issues/new/choose).

## Known limitations

- The private custom domain uses a public ACM certificate that must be
  DNS-validated in a **public** zone; a purely private name never validates.
  See the [runbook](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/blob/main/docs/RUNBOOK.md#known-limitations).
- Validated end to end in a real AWS account: Lambda API + UI, DynamoDB,
  Secrets Manager, EventBridge Scheduler and EC2 start/stop by tags. The
  private network layer (custom domain + bastion tunnel) is not yet validated
  end to end.

## Extending beyond EC2

Implement the `ResourceProvider` protocol (`resolve` / `start` / `stop`) in
`backend/services/` for the new compute type and register it (import the
module from `router.py` so registration also happens in a fresh Lambda
process); the router, domain, scheduling, and history layers are unchanged.
Rules default to the `ec2` provider. See [CONTRIBUTING](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/blob/main/docs/CONTRIBUTING.md).

## License

[Apache License 2.0](https://github.com/LucianoLoyola/terraform-aws-finops-scheduler/blob/main/LICENSE).
