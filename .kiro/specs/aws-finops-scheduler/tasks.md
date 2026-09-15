# Implementation Plan: AWS-FinOps-Scheduler

## Overview

This plan converts the design into incremental, code-only steps. The backend is Python + boto3 (single Lambda serving REST API, SPA, and scheduler executor), the frontend is React + Vite + TypeScript, and the infrastructure is a flat Terraform module consumed via Terragrunt.

The build order mirrors the layered architecture (`handler → router → {domain, services} → repositories`): the harness and dispatch skeleton come first, then the pure/mockable core (data layer, EC2 selection, auth, scheduling), then the SPA, then infrastructure, CI/CD, and end-to-end packaging. Each task builds on the previous ones and wires new code into the existing dispatch/router so there is no orphaned code.

Testing follows the design's dual strategy:
- **Property-based tests** (Hypothesis + pytest, moto for AWS fakes) cover Properties 1–31, one PBT per property, each running `@settings(max_examples=100)` minimum and tagged `# Feature: aws-finops-scheduler, Property {n}: {text}`.
- **Unit / integration tests** (pytest) cover concrete cases and external-service behavior.
- **Frontend tests** use Vitest + React Testing Library.
- **Infrastructure tests** use `terraform fmt -check`, `terraform validate`, `tflint`, and plan assertions — never property tests.

All test sub-tasks are marked optional (`*`). Unit tests are written but, per the user's decision, are NOT part of the PR gate (only Terraform fmt/validate/tflint + Lambda build block merges — see Task 10).

## Tasks

- [x] 1. Repository skeleton, Lambda dispatch base, and pytest harness
  - Create a FLAT structure at the existing git repo root (do NOT nest inside a same-named subfolder): `backend/`, `frontend/`, `examples/`, `.boilerplate/`, `scripts/`, `.github/workflows/`, and reserve root level for the Terraform `*.tf` files added later
  - Set up the Python backend package under `backend/` with `pyproject.toml`/`requirements.txt` (boto3, passlib[bcrypt], PyJWT, tzdata) and dev deps (pytest, hypothesis, moto)
  - Implement `backend/handler.py` entrypoint that classifies each invocation as HTTP vs scheduler vs unknown and delegates (no business logic in the entrypoint)
  - Implement `backend/router.py` with route table skeleton, `GET /api/health` returning 200, and the auth-middleware seam (pass-through for now)
  - Configure the pytest harness (`backend/tests/`, `conftest.py`) with Hypothesis default `max_examples=100`
  - _Requirements: 10.1, 10.2, 10.5, 10.6_

  - [x]* 1.1 Write unit tests for health route and EventBridge event routing
    - Assert `GET /api/health` returns 200 without auth
    - Assert a `{"source":"scheduler","rule_id":...}` event is routed to the scheduled-execution seam and an HTTP event to the REST seam
    - _Requirements: 10.1, 10.2, 10.5_

- [x] 2. Data models and DynamoDB persistence layer
  - [x] 2.1 Implement domain models and history TTL
    - Add `backend/domain/history.py` with the `HistoryEvent` model and pure `compute_ttl(created_at_epoch, history_ttl_days)` returning `created_epoch + days*86400`
    - Add the `ActionResult` dataclass shared by services
    - _Requirements: 6.1, 6.2_

  - [x]* 2.2 Write property test for history TTL computation
    - **Property 18: History TTL computation**
    - **Validates: Requirements 6.1, 6.2**
    - Hypothesis over creation epoch and `history_ttl_days` in 1–365; tag `# Feature: aws-finops-scheduler, Property 18: ...`

  - [x] 2.3 Implement DynamoDB base client with retry-up-to-3
    - Add `backend/repositories/dynamo.py` with the base client, marshalling helpers, and a wrapper that retries a read/write up to 3 attempts then raises a persistence error, leaving the record unmodified
    - _Requirements: 11.5_

  - [x]* 2.4 Write property test for persistence retry behavior
    - **Property 20: Persistence retries up to three times then errors**
    - **Validates: Requirements 11.5**
    - Hypothesis over transient-failure sequences of length 0..4 with moto/mock; assert attempts never exceed 3 and record unmodified on failure; tag comment

  - [x] 2.5 Implement rules, history, and config repositories
    - Add `backend/repositories/rules_repo.py` (CRUD on `rules`), `history_repo.py` (put + query-by-recency, most-recent-first), `config_repo.py` (read/write `config`, incl. login-attempt tracking)
    - Repos read their target table names from configuration/env
    - _Requirements: 6.4, 6.7, 6.8, 11.3, 11.4_

  - [x]* 2.6 Write property test for history recency ordering
    - **Property 19: History is returned most-recent-first**
    - **Validates: Requirements 6.4**
    - Hypothesis over sets of records with moto DynamoDB; assert descending-by-timestamp ordering; tag comment

  - [x]* 2.7 Write unit tests for repositories against moto
    - Empty history returns `[]` (Req 6.7); repos target configured table names (Req 11.3, 11.4); history write failure surfaces a history-write error (Req 6.8)
    - _Requirements: 6.7, 6.8, 11.3, 11.4_

- [x] 3. Checkpoint - data layer
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. EC2 resource selection and manual actions
  - [x] 4.1 Define the resource provider abstraction and EC2 provider
    - Add `backend/services/resource_provider.py` (`ResourceProvider` Protocol: `resolve`, `start`, `stop`) and `backend/services/ec2_service.py` implementing tag resolution with AND semantics and per-instance `ActionResult` on start/stop; a tag-query failure records a failed outcome and returns an error
    - Register `EC2Provider` in a `resource_type → provider` registry defaulting to `ec2`
    - _Requirements: 3.3, 3.5, 3.6, 3.7, 3.8, 5.2, 5.3, 5.4_

  - [x]* 4.2 Write property test for tag selector matching
    - **Property 12: Tag selector matches exactly the superset instances**
    - **Validates: Requirements 3.3, 5.2**
    - Hypothesis over EC2 inventories + selectors with moto EC2; assert exact AND-match set; tag comment

  - [x]* 4.3 Write property test for action provider fan-out
    - **Property 14: Action invokes the provider on exactly the matched instances**
    - **Validates: Requirements 3.5, 3.6, 4.1, 4.2**
    - Hypothesis over matched sets with a mocked provider for start and stop; tag comment

  - [x]* 4.4 Write property test for per-instance error isolation
    - **Property 16: Per-instance errors are isolated**
    - **Validates: Requirements 3.8, 4.5**
    - Hypothesis over arbitrary erroring subsets; assert failed outcomes recorded with detail while others still processed; tag comment

  - [x] 4.5 Implement validation for manual action input and the `POST /api/actions` route
    - Add manual-action request parsing/validation (reject missing action/selector or action ∉ {start, stop}); wire the route in `router.py` to resolve by tag selector, execute per-instance, record history, and summarize affected instances; no-match returns success indicating no matches; partial/total failure returns an error response
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 5.3_

  - [x]* 4.6 Write property test for no-match outcome
    - **Property 13: No-match records a none-affected outcome**
    - **Validates: Requirements 3.4, 4.4, 5.3**
    - Hypothesis over selectors matching no instances; assert no start/stop invoked and none-affected recorded (+ manual success response); tag comment

  - [x]* 4.7 Write property test for per-instance outcome recording and summary
    - **Property 15: Per-instance outcomes are recorded and summarized**
    - **Validates: Requirements 3.7, 4.3**
    - Hypothesis over matched sets; assert exactly one result entry per affected instance and manual response summarizes them; tag comment

  - [x]* 4.8 Write property test for manual request input validation
    - **Property 17: Manual request input validation**
    - **Validates: Requirements 4.6**
    - Hypothesis over malformed `POST /api/actions` bodies; assert validation error; tag comment

  - [x]* 4.9 Write integration test for tag-query failure
    - Mocked describe failure → failed outcome recorded and error response (Req 5.4)
    - _Requirements: 5.4_

- [x] 5. Checkpoint - EC2 selection and manual actions
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Authentication: Secrets Manager, JWT, rate limiting, and password change
  - [x] 6.1 Implement Auth_Secret access and bcrypt hashing
    - Add `backend/auth/secrets.py` to get/put the secret and hash/verify passwords with `passlib` bcrypt; model the secret shape (`username`, `password_hash`, `jwt_signing_key`, `must_reset`)
    - _Requirements: 7.1, 8.4, 8.5_

  - [x] 6.2 Implement JWT issue/validate
    - Add `backend/auth/jwt.py` issuing HS256 tokens with an `exp` between 5 and 60 minutes (default 15) and validating signature + expiry
    - _Requirements: 7.2, 7.3, 7.8_

  - [x]* 6.3 Write property test for JWT round-trip with bounded expiry
    - **Property 21: JWT issue/validate round-trip with bounded expiry**
    - **Validates: Requirements 7.2, 7.3**
    - Hypothesis over valid credentials; assert validates against key, subject matches, `exp − iat` in [5,60] min; tag comment

  - [x]* 6.4 Write property test for token rejection
    - **Property 22: Invalid, missing, or expired tokens are rejected without processing**
    - **Validates: Requirements 7.5, 7.6, 7.8**
    - Hypothesis over missing/tampered/past-`exp` tokens; assert rejection and operation not processed; tag comment

  - [x] 6.5 Implement login endpoint, auth middleware, and rate limiting
    - Wire `POST /api/login` (bcrypt verify → issue JWT; indistinguishable `invalid_credentials`; 403 `password_reset_required` when `must_reset`); enforce middleware over `/api/*` except `POST /api/login` and `GET /api/health`; per-username lockout of 5 failures / 15-minute window using `config`
    - _Requirements: 7.4, 7.5, 7.6, 7.7, 7.9_

  - [x]* 6.6 Write property test for indistinguishable credential failure
    - **Property 23: Credential failure is indistinguishable and yields no token**
    - **Validates: Requirements 7.4**
    - Hypothesis over invalid-username and invalid-password cases; assert identical body and no token; tag comment

  - [x]* 6.7 Write property test for login refusal while reset required
    - **Property 24: Login refused while reset is required**
    - **Validates: Requirements 7.7**
    - Hypothesis over valid credentials with `must_reset=true`; assert refusal and no token; tag comment

  - [x]* 6.8 Write property test for lockout after five failures
    - **Property 25: Lockout after five failures within the window**
    - **Validates: Requirements 7.9**
    - Hypothesis over failure sequences; assert lockout after 5 within 15 min; tag comment

  - [x] 6.9 Implement password change endpoint and must_reset gating
    - Wire `POST /api/password` requiring a valid authenticated context (allowed while `must_reset`); validate new password (≥12 chars, ≥1 letter, ≥1 digit); rewrite secret and set `must_reset=false`; while `must_reset` is true, gate all other protected endpoints with a password-change-required response
    - _Requirements: 8.2, 8.3, 8.4, 8.5, 8.6_

  - [x]* 6.10 Write property test for reset gating
    - **Property 26: Reset gating allows only the password endpoint**
    - **Validates: Requirements 8.2**
    - Hypothesis over protected endpoints while `must_reset=true`; assert only `POST /api/password` proceeds; tag comment

  - [x]* 6.11 Write property test for password change round-trip
    - **Property 27: Password change round-trip clears the reset flag**
    - **Validates: Requirements 8.4, 8.5**
    - Hypothesis over valid new passwords; assert hash verifies and `must_reset=false`; tag comment

  - [x]* 6.12 Write property test for weak password rejection
    - **Property 28: Weak passwords are rejected without change**
    - **Validates: Requirements 8.6**
    - Hypothesis over passwords <12 chars / no letter / no digit; assert rejection and secret unmodified; tag comment

  - [x]* 6.13 Write unit tests for auth allowlist and unauthenticated password change
    - Unauthenticated `POST /api/password` rejected (Req 8.3); health/login allowlist behavior (Req 7.5)
    - _Requirements: 7.5, 8.3_

- [x] 7. Checkpoint - authentication
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 8. Scheduling engine and EventBridge Scheduler provisioning
  - [x] 8.1 Implement rule validation and preset→cron translation
    - Add `backend/domain/rules.py` (`Rule` model + field validation: action, time hour 0–23 / minute 0–59, IANA timezone, tag selector 1–50, preset/day subsets, 0–366 valid exception dates, cron mode) and `backend/domain/schedule.py` (`preset_to_cron`, IANA tz validation, custom-cron validation, exception-date evaluation in the rule timezone)
    - _Requirements: 1.2, 1.3, 1.4, 1.5, 1.8, 1.9, 1.10, 1.11, 5.1_

  - [x]* 8.2 Write property test for rule validation
    - **Property 1: Rule validation accepts valid rules and rejects a single invalid field naming it**
    - **Validates: Requirements 1.2, 1.4, 1.5, 1.10**
    - Hypothesis over valid rules and single-field perturbations; tag comment

  - [x]* 8.3 Write property test for tag selector size bounds
    - **Property 2: Tag selector size bounds**
    - **Validates: Requirements 5.1**
    - Hypothesis over selectors of size 0..51; accept iff 1–50; tag comment

  - [x]* 8.4 Write property test for timezone validity gate
    - **Property 3: Timezone validity gate**
    - **Validates: Requirements 1.8, 2.4**
    - Hypothesis over valid/invalid IANA strings; assert reject + table unmodified on invalid; tag comment

  - [x]* 8.5 Write property test for custom cron validity gate
    - **Property 4: Custom cron validity gate**
    - **Validates: Requirements 1.3, 1.9**
    - Hypothesis over cron expressions; accept iff valid, else cron error + table unmodified; tag comment

  - [x]* 8.6 Write property test for preset→cron translation
    - **Property 6: Preset-to-cron translation correctness**
    - **Validates: Requirements 1.11, 2.3**
    - Hypothesis over presets/params; assert minute/hour used, exactly one of DOM/DOW is `?`, correct enumeration; tag comment

  - [x] 8.7 Implement scheduler service (EventBridge Scheduler CRUD)
    - Add `backend/services/scheduler_service.py`: create/update/delete one schedule per rule (`finops-<rule_id>`), set cron + IANA tz + target input `{"source":"scheduler","rule_id":<id>}`; provision-before-persist on create; idempotent delete (swallow ResourceNotFound)
    - _Requirements: 2.1, 2.2, 2.3, 2.5, 2.6, 2.7, 2.8_

  - [x]* 8.8 Write property test for schedule mirrors rule
    - **Property 7: Schedule mirrors its rule**
    - **Validates: Requirements 2.1, 2.3, 2.5, 2.6, 2.8**
    - Hypothesis over rules with mocked Scheduler; assert cron/tz/target on create+edit, removal on delete, exactly one per rule; tag comment

  - [ ]* 8.9 Write property test for provisioning-failure safety
    - **Property 8: Provisioning failure does not create an active rule**
    - **Validates: Requirements 2.2**
    - Hypothesis over creations where provisioning fails; assert rule not persisted active + error; tag comment

  - [x]* 8.10 Write property test for idempotent delete
    - **Property 9: Delete is idempotent w.r.t. a missing schedule**
    - **Validates: Requirements 2.7**
    - Hypothesis over deletions with an already-absent schedule; assert success; tag comment

  - [ ] 8.11 Implement rules CRUD endpoints wiring domain + repo + scheduler
    - Wire `POST/GET/PUT/DELETE /api/rules` (and `GET /api/rules/{id}`) in `router.py`: validate → provision/update/delete schedule → persist; 404 on missing rule for edit/delete; 502 on provisioning failure
    - _Requirements: 1.1, 1.6, 1.7, 1.12, 2.4_

  - [ ]* 8.12 Write property test for rule CRUD round-trip and not-found
    - **Property 5: Rule CRUD round-trip and not-found**
    - **Validates: Requirements 1.1, 1.6, 1.7, 1.12**
    - Hypothesis over valid rules with moto DynamoDB + mocked Scheduler; assert create/read/edit/delete round-trip and not-found rejection; tag comment

  - [ ] 8.13 Implement the scheduled-execution handler
    - Implement `execute_rule` invoked from the scheduler dispatch: load rule (record failed if load exceeds 10s; skipped if missing), evaluate exceptions in the rule timezone (skip + record), resolve by tags, start/stop, record per-instance/none/failed outcomes to history
    - _Requirements: 3.1, 3.2, 3.4, 3.7, 3.8, 3.9_

  - [ ]* 8.14 Write property test for exception-date skipping
    - **Property 10: Exception dates are skipped in the rule's timezone**
    - **Validates: Requirements 3.2**
    - Hypothesis over rules whose current date (in rule tz) is an exception; assert skip + no start/stop + skipped outcome; tag comment

  - [ ]* 8.15 Write property test for missing-rule-at-execution
    - **Property 11: Missing rule at execution is skipped**
    - **Validates: Requirements 3.9**
    - Hypothesis over invocations referencing absent rules; assert skipped + no start/stop; tag comment

  - [ ]* 8.16 Write integration test for scheduled load timeout
    - Mocked slow/failed rule load → failed outcome recorded (Req 3.1)
    - _Requirements: 3.1_

- [ ] 9. Router dispatch/routing/error-masking property coverage
  - [ ]* 9.1 Write property test for invocation dispatch classification
    - **Property 29: Invocation dispatch classification**
    - **Validates: Requirements 10.1, 10.5, 10.6**
    - Hypothesis over events; assert HTTP vs scheduler vs unknown classification and correct routing; tag comment

  - [ ]* 9.2 Write property test for HTTP routing and SPA fallback
    - **Property 30: HTTP request routing and SPA fallback**
    - **Validates: Requirements 10.2, 10.3, 10.4**
    - Hypothesis over paths; `/api/` → REST, asset → asset+content-type, else `index.html`+HTML; tag comment

  - [ ]* 9.3 Write property test for unhandled error masking
    - **Property 31: Unhandled REST errors are masked**
    - **Validates: Requirements 10.7**
    - Hypothesis over handlers raising unhandled errors; assert generic error with no internal detail; tag comment

- [ ] 10. Checkpoint - scheduling engine and executor
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 11. Frontend SPA (React + Vite + TypeScript) and supporting endpoints
  - [ ] 11.1 Implement the list endpoints consumed by the UI
    - Wire `GET /api/instances` (list EC2 instances via ec2_service) and `GET /api/history` (most-recent-first) in `router.py`
    - _Requirements: 6.4, 6.7_

  - [ ] 11.2 Scaffold the Vite + TS SPA and API client
    - Initialize `frontend/` (Vite + React + TS + component library) and `frontend/src/api/client.ts` attaching `Authorization: Bearer <jwt>`, handling 401 → login and the password-reset flow
    - _Requirements: 7.5, 7.6, 8.2_

  - [ ] 11.3 Implement Login, Instances, Rules, and History pages
    - Build the four pages wired to the API client (login/token storage, instance list + manual start/stop, rule list/edit/delete, history view)
    - _Requirements: 1.1, 1.6, 1.7, 4.1, 4.2, 6.4_

  - [ ] 11.4 Implement the ScheduleBuilder component
    - Build the visual rule builder: preset selector (everyday / weekdays L–V / specific weekdays / specific days of month), time + IANA timezone pickers, custom-cron mode, and exception-date management, producing the rule payload shape
    - _Requirements: 1.2, 1.3, 1.4, 1.5_

  - [ ]* 11.5 Write Vitest/RTL tests for ScheduleBuilder and api/client
    - ScheduleBuilder preset/custom toggling, exception management, produced payload shape; client JWT attachment, 401 → login, password-reset flow
    - _Requirements: 1.2, 1.3, 1.5, 7.6, 8.2_

- [ ] 12. Terraform core module and version pinning
  - [ ] 12.1 Implement versions.tf and variables.tf
    - Add root `versions.tf` (`required_version = ">= 1.16, < 2.0"`, `aws` + `random` pinned min-inclusive/max-exclusive) and `variables.tf` (`vpc_id`, `subnet_ids` with 1–6 validation, `history_ttl_days` 1–365 default 90, `enable_bastion_access` bool default false, `domain`, `hosted_zone`)
    - _Requirements: 6.5, 6.6, 12.7, 12.8, 13.1, 13.5, 14.1, 14.2, 14.3, 14.4_

  - [ ] 12.2 Implement data.tf (DynamoDB tables)
    - Add `data.tf`: 3 on-demand tables (`rules`, `history`, `config`), TTL enabled on `history.ttl`, recency GSI on `history`
    - _Requirements: 6.3, 11.1, 11.2_

  - [ ] 12.3 Implement compute.tf (Lambda + least-privilege IAM)
    - Add `compute.tf`: Lambda packaging backend + SPA, IAM role granting EC2 Describe/Start/Stop, DynamoDB item actions per-table + history GSI, Scheduler CRUD (scoped to group), SecretsManager Get/Put on the secret ARN, and CloudWatch Logs
    - _Requirements: 11.1_

  - [ ] 12.4 Implement secrets.tf (Auth_Secret + bootstrap + resource policy)
    - Add `secrets.tf`: `random_password` + `random_bytes`, secret with `must_reset=true`, resource policy Allow-only the Lambda role (exactly 1 principal) + explicit Deny for all others
    - _Requirements: 8.1, 9.1, 9.2, 9.4_

  - [ ] 12.5 Implement scheduler.tf (EventBridge Scheduler group/permissions) and main.tf/outputs.tf wiring
    - Add `scheduler.tf` (scheduler group + permissions) and `main.tf`/`outputs.tf` wiring locals and outputs (api url, custom domain, secret ARN, scheduler group, bastion id)
    - _Requirements: 2.1_

  - [ ]* 12.6 Add fmt/validate/tflint and plan-assertion checks for core resources
    - `terraform fmt -check`, `terraform validate`, `tflint`; plan assertions: 3 tables + TTL on `history.ttl` + default 90, `history_ttl_days` 1–365 validation, single Allow + explicit Deny on the secret policy, missing provider constraint fails init
    - _Requirements: 6.3, 6.5, 6.6, 9.1, 9.2, 9.4, 11.1, 11.2, 14.4_

- [ ] 13. Terragrunt scaffold and examples
  - [ ] 13.1 Implement the Terragrunt scaffold and complete example
    - Add `.boilerplate/boilerplate.yml`, `.boilerplate/terragrunt.hcl`, root `terragrunt.hcl`, and `examples/complete/terragrunt.hcl` referencing the module with all required inputs
    - _Requirements: 14.5, 14.6, 14.7, 14.8_

  - [ ]* 13.2 Add scaffold + example validation checks
    - Assert `terragrunt scaffold` runs without error and `terraform validate` passes for `examples/complete`
    - _Requirements: 14.5, 14.6, 14.7_

- [ ] 14. Terraform private network exposure
  - [ ] 14.1 Implement network.tf
    - Add `network.tf`: VPC Interface Endpoint for `execute-api` (+SG 443 from internal CIDR), API Gateway REST PRIVATE with resource policy Allow-only-`aws:SourceVpce` + explicit Deny, regional ACM cert, private custom domain + domain name access association to the VPCE, Route53 private hosted zone alias `finops-scheduler.<domain>`
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6_

  - [ ]* 14.2 Add validate/plan assertions for network resources
    - Assert PRIVATE endpoint config, VPCE for execute-api, Allow-only/Deny resource policy, custom domain + Route53 + ACM + access association, and `vpc_id`/`subnet_ids` validation
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.8_

- [ ] 15. Terraform optional bastion
  - [ ] 15.1 Implement bastion.tf
    - Add `bastion.tf` with `count = enable_bastion_access ? 1 : 0`: t4g.nano AL2023 arm64, no public IP, private subnet, instance profile for SSM Session Manager, SG egress 443 to the VPCE
    - _Requirements: 13.2, 13.3, 13.4_

  - [ ]* 15.2 Add plan assertions for bastion flag on/off
    - Assert bastion resources exist when `enable_bastion_access=true` and none when `false`; non-boolean fails validation
    - _Requirements: 13.2, 13.3, 13.4, 13.5_

- [ ] 16. CI/CD workflows
  - [ ] 16.1 Implement the PR gate workflow
    - Add `.github/workflows/pr-checks.yml` (PR → main): `terraform fmt -check`, `terraform validate`, `tflint`, and Lambda deployment-package build as required blocking checks; unit tests intentionally excluded from the gate
    - _Requirements: 15.1, 15.2, 15.3, 15.7_

  - [ ] 16.2 Implement the release workflow
    - Add `.github/workflows/release.yml` (push to main): derive semantic version → create `vX.Y.Z` tag → create GitHub Release so the public registry indexes `terraform-aws-finops-scheduler`; report a failing status if publication fails
    - _Requirements: 15.4, 15.5, 15.6_

- [ ] 17. End-to-end integration, packaging, and docs
  - [ ] 17.1 Implement the build/packaging script
    - Add `scripts/build.sh`: build the frontend, copy the bundle into the backend `static/`, and zip the Python + assets into the Lambda deployment package; ensure `compute.tf` consumes this artifact so the SPA is served by the Lambda (SPA fallback wired in `router.py`)
    - _Requirements: 10.3, 10.4_

  - [ ] 17.2 Write the README
    - Document the name AWS-FinOps-Scheduler, all variables, prerequisites (existing VPC, domain, Route53 zone), access guidance (VPN and bastion/SSM `AWS-StartPortForwardingSessionToRemoteHost`), Terragrunt scaffold usage, and the Terragrunt `>= 1.1, < 2.0` constraint
    - _Requirements: 13.3, 14.8_

  - [ ]* 17.3 Add packaged-artifact smoke tests
    - Automated checks that the built package contains the SPA under `static/` and that the handler serves `index.html` for a non-`/api/` path and an asset for a bundled path
    - _Requirements: 10.3, 10.4_

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP. Core implementation tasks are never optional.
- Per the user's decision, unit tests are written but are NOT part of the PR gate — only Terraform fmt/validate/tflint plus the Lambda build block merges (Task 16.1).
- Backend property tests use Hypothesis + pytest with moto for AWS fakes, run a minimum of 100 examples, and each carries the traceability tag `# Feature: aws-finops-scheduler, Property {n}: {text}`. Each PBT sub-task references its specific property and the requirements it validates.
- Infrastructure tasks use `terraform fmt -check` / `validate` / `tflint` / plan assertions only — no property tests (PBT is not appropriate for IaC).
- Each task references specific requirement sub-clauses for traceability; checkpoints ensure incremental validation.
- Frontend tests use Vitest + React Testing Library.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "2.1", "2.3", "12.1"] },
    { "id": 1, "tasks": ["2.2", "2.4", "2.5", "4.1", "6.1", "6.2", "8.1", "12.2", "12.4"] },
    { "id": 2, "tasks": ["2.6", "2.7", "4.2", "4.3", "4.4", "6.3", "6.4", "8.2", "8.3", "8.4", "8.5", "8.6", "8.7", "12.3", "12.5"] },
    { "id": 3, "tasks": ["4.5", "6.5", "6.9", "8.8", "8.9", "8.10", "8.11", "8.13", "12.6", "14.1", "15.1"] },
    { "id": 4, "tasks": ["4.6", "4.7", "4.8", "4.9", "6.6", "6.7", "6.8", "6.10", "6.11", "6.12", "6.13", "8.12", "8.14", "8.15", "8.16", "9.1", "9.2", "9.3", "11.1", "13.1", "14.2", "15.2", "16.1", "16.2"] },
    { "id": 5, "tasks": ["11.2", "13.2", "17.1"] },
    { "id": 6, "tasks": ["11.3", "11.4", "17.2"] },
    { "id": 7, "tasks": ["11.5", "17.3"] }
  ]
}
```
