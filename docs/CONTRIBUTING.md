# Contributing to AWS-FinOps-Scheduler

Thanks for considering a contribution. This project is community-maintained;
all pull requests require review and approval from a project owner before
merging into `main`.

## Ground rules

- `main` is protected: no direct pushes. All changes go through a pull request.
- At least one approval from a code owner (see `.github/CODEOWNERS`) is
  required, and all required status checks must pass.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/)
  (`feat:`, `fix:`, `docs:`, `chore:`, `ci:`, ...). Releases and version bumps
  are derived automatically from this history (see "Releases" below) — PRs
  with non-conventional commit messages will not produce a correct changelog
  entry.

## Development setup

See the [Setup Runbook](./RUNBOOK.md) for deploying the module, and the
sections below for local development.

### Backend (Python)

```bash
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q -n auto          # parallel run; -n auto uses all CPU cores
```

Property-based tests (Hypothesis) run 100+ generated cases per property by
design — expect the full suite to take a few minutes locally. CI runs it in
parallel via `pytest-xdist` and as a **non-blocking** check (see below).
CI uses a lighter Hypothesis profile (`HYPOTHESIS_PROFILE=ci`, 25 examples per
property, no deadline) because shared runners are slower; run it locally with
`HYPOTHESIS_PROFILE=ci pytest -q -n auto` for a quick pass.

### Frontend (Node >= 20)

```bash
cd frontend
nvm use 20
npm install --legacy-peer-deps
npm test
npm run build   # emits into ../backend/static
```

### Terraform module

```bash
terraform fmt -check -recursive
terraform init -backend=false
terraform validate
tflint --init && tflint
```

## What blocks a merge vs. what doesn't

| Check | Blocking? | Workflow |
|---|---|---|
| `terraform fmt -check` / `validate` / `tflint` | **Yes** | `pr-checks.yml` |
| Lambda deployment package build | **Yes** | `pr-checks.yml` |
| CODEOWNERS review approval | **Yes** | branch protection |
| Backend pytest / frontend vitest | No (informational) | `tests.yml` |

Unit and property-based tests are intentionally **not** a required check —
they are slow by design (hundreds of generated cases per property) and are
surfaced for visibility, not as a merge gate. Please still run them locally
before opening a PR; a consistently failing test suite will be flagged in
review even though CI won't block on it.

## Releases

This repo uses [release-please](https://github.com/googleapis/release-please)
driven by Conventional Commits on `main`. Merging to `main` either opens/updates
a "release PR" or, when that release PR is merged, creates a `vX.Y.Z` tag and a
GitHub Release. The public Terraform Registry indexes the module from these
tagged releases automatically (repo is public, named
`terraform-aws-finops-scheduler`).

## Adding a new resource provider (ECS, EKS, RDS, Beanstalk, ...)

The backend's `services/` layer is built around a `ResourceProvider` protocol
(`resolve`, `start`, `stop`) so new compute types can be added without
touching the router, domain, or history layers. See
`backend/services/resource_provider.py` and `backend/services/ec2_service.py`
for the reference implementation, and the [Roadmap](../README.md#roadmap) for
what's planned next.

## Reporting bugs / requesting features

Use the issue templates (bug report / feature request). Please redact account
IDs, ARNs, and secrets from logs before posting.

## Security

Do not open a public issue for a security vulnerability. See
[SECURITY.md](../SECURITY.md) for how to report it privately.
