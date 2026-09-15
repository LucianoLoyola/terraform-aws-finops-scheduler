# Requirements Document

## Introduction

AWS-FinOps-Scheduler is a low-cost, serverless tool for centralized management of scheduled and manual start/stop of Amazon EC2 instances within a single AWS account. It provides a private web UI with its own authentication, configurable schedule rules with complex recurrence and exception handling, and full history retention with a configurable time-to-live. The MVP is scoped to EC2 start/stop, with an architecture designed to be extensible to other AWS compute services (RDS, ECS, EKS, Elastic Beanstalk).

The system is deployed once per AWS account as a reusable Terraform module consumable via Terragrunt. It runs on a single AWS Lambda that serves both the REST API and the React single-page application, persists state in DynamoDB, and is exposed exclusively through a private API Gateway REST endpoint with no public internet exposure. The overarching design goal is minimum operating cost through serverless, scale-to-zero components.

## Glossary

- **Scheduler_System**: The complete AWS-FinOps-Scheduler solution deployed within a single AWS account.
- **Compute_Lambda**: The single AWS Lambda function (Python + boto3) that serves the REST API, serves the SPA, and processes scheduled invocations.
- **Web_UI**: The React single-page application served by the Compute_Lambda.
- **REST_API**: The HTTP interface exposed under the `/api/*` path prefix, fronted by a private API Gateway REST API using proxy integration.
- **Scheduler_Invocation**: An invocation of the Compute_Lambda originating from EventBridge Scheduler, identified by a payload of the form `{"source":"scheduler","rule_id":...}`.
- **HTTP_Invocation**: An invocation of the Compute_Lambda originating from API Gateway REST proxy integration.
- **Schedule_Rule**: A user-configured definition of when and against which resources a start or stop action is executed.
- **Rule_Preset**: A predefined recurrence pattern (everyday, weekdays Monday-Friday, specific weekdays, specific days of the month).
- **Custom_Cron**: A user-supplied cron expression used when a Schedule_Rule is in custom mode.
- **Exception_Date**: A calendar date on which an otherwise-scheduled action is skipped (holiday or exclusion).
- **Tag_Selector**: A set of AWS tag key/value criteria used to select the EC2 instances targeted by an action.
- **Manual_Action**: A user-initiated start or stop operation triggered from the Web_UI via `POST /api/actions`.
- **Rules_Table**: The DynamoDB table storing Schedule_Rule definitions.
- **History_Table**: The DynamoDB table storing action execution records, with a `ttl` attribute for automatic expiration.
- **Config_Table**: The DynamoDB table storing Scheduler_System configuration.
- **History_TTL_Days**: The configurable number of days after which History_Table records expire, expressed as the `history_ttl_days` variable.
- **Auth_Secret**: The AWS Secrets Manager secret storing the username, password hash, JWT signing key, and the `must_reset` flag.
- **JWT_Token**: A JSON Web Token signed with HS256 using the signing key from the Auth_Secret, carrying an expiration claim.
- **Auth_Middleware**: The Compute_Lambda logic that authorizes REST_API requests.
- **VPC_Endpoint**: The VPC Interface Endpoint for `execute-api` through which the REST_API is reached.
- **Bastion_Instance**: An optional t4g.nano Amazon Linux 2023 arm64 EC2 instance for SSM-based access to the Web_UI.
- **Terraform_Module**: The reusable Terraform module that deploys the Scheduler_System.
- **CI_Pipeline**: The GitHub Actions automation for pull request validation and release.
- **Terraform_Registry**: The public Terraform Registry where the module is published under the name `terraform-aws-finops-scheduler`.

## Requirements

### Requirement 1: Schedule Rule Management

**User Story:** As a FinOps operator, I want to create, edit, and delete schedule rules with flexible recurrence patterns, so that I can automate EC2 start/stop on the cadence my workloads require.

#### Acceptance Criteria

1. WHEN an authenticated user submits a request to create a Schedule_Rule, THE Scheduler_System SHALL persist the Schedule_Rule in the Rules_Table and return a confirmation containing the stored Schedule_Rule identifier.
2. THE Scheduler_System SHALL support Rule_Preset values of everyday, weekdays Monday-Friday, specific weekdays (any non-empty subset of the 7 days Monday through Sunday), and specific days of the month (any non-empty subset of integer values 1 through 31).
3. WHERE a Schedule_Rule uses custom mode, THE Scheduler_System SHALL accept a Custom_Cron expression as the recurrence definition.
4. THE Scheduler_System SHALL require each Schedule_Rule to specify a start-or-stop action (exactly one of the values start or stop), an execution time expressed as hour (0-23) and minute (0-59), and an IANA timezone identifier.
5. THE Scheduler_System SHALL allow each Schedule_Rule to include a list of 0 to 366 Exception_Date values, where each Exception_Date is a valid calendar date.
6. WHEN an authenticated user submits a request to edit an existing Schedule_Rule, THE Scheduler_System SHALL update the stored Schedule_Rule in the Rules_Table.
7. WHEN an authenticated user submits a request to delete an existing Schedule_Rule, THE Scheduler_System SHALL remove the Schedule_Rule from the Rules_Table.
8. IF a Schedule_Rule create or edit request specifies an IANA timezone identifier that is not recognized, THEN THE Scheduler_System SHALL reject the request without modifying the Rules_Table and return an error response indicating the timezone identifier is unrecognized.
9. IF a Schedule_Rule create or edit request in custom mode specifies a Custom_Cron expression that is not valid, THEN THE Scheduler_System SHALL reject the request without modifying the Rules_Table and return an error response indicating the cron expression is invalid.
10. IF a Schedule_Rule create or edit request omits a required field (action, execution time, or IANA timezone identifier) or provides a value outside its permitted range, THEN THE Scheduler_System SHALL reject the request without modifying the Rules_Table and return an error response indicating which field is missing or invalid.
11. IF a Schedule_Rule create or edit request in specific-days-of-the-month mode specifies a day value that does not occur in a given month, THEN THE Scheduler_System SHALL not trigger an execution for that day in that month.
12. IF an edit or delete request references a Schedule_Rule identifier that does not exist in the Rules_Table, THEN THE Scheduler_System SHALL reject the request without modifying the Rules_Table and return an error response indicating the Schedule_Rule was not found.

### Requirement 2: EventBridge Scheduler Provisioning per Rule

**User Story:** As a FinOps operator, I want each schedule rule to be backed by its own scheduler entry with native timezone handling, so that rules fire reliably at the local time I configured.

#### Acceptance Criteria

1. WHEN a Schedule_Rule is created, THE Scheduler_System SHALL provision exactly one EventBridge Scheduler schedule that corresponds to that Schedule_Rule.
2. IF provisioning of the EventBridge Scheduler schedule fails during Schedule_Rule creation, THEN THE Scheduler_System SHALL not persist the Schedule_Rule as active and SHALL return an error response indicating that provisioning failed.
3. THE Scheduler_System SHALL configure each EventBridge Scheduler schedule with the IANA timezone of its Schedule_Rule.
4. IF the timezone of a Schedule_Rule is not a valid IANA timezone identifier, THEN THE Scheduler_System SHALL reject the operation and SHALL return an error response indicating that the timezone is invalid.
5. WHEN a Schedule_Rule is edited, THE Scheduler_System SHALL update the corresponding EventBridge Scheduler schedule within 60 seconds so that its trigger time and IANA timezone match the edited Schedule_Rule.
6. WHEN a Schedule_Rule is deleted, THE Scheduler_System SHALL delete the corresponding EventBridge Scheduler schedule.
7. IF no EventBridge Scheduler schedule corresponding to a deleted Schedule_Rule exists, THEN THE Scheduler_System SHALL complete the deletion of the Schedule_Rule without returning an error.
8. THE Scheduler_System SHALL configure each EventBridge Scheduler schedule to invoke the Compute_Lambda with a payload of the form `{"source":"scheduler","rule_id":<rule identifier>}`, where `rule_id` is the unique identifier of the corresponding Schedule_Rule.

### Requirement 3: Scheduled Action Execution

**User Story:** As a FinOps operator, I want scheduled rules to start or stop the selected EC2 instances at the configured time while honoring exception dates, so that automation respects holidays and exclusions.

#### Acceptance Criteria

1. WHEN the Compute_Lambda receives a Scheduler_Invocation, THE Compute_Lambda SHALL load the referenced Schedule_Rule from the Rules_Table, and IF the load does not complete within 10 seconds THEN THE Compute_Lambda SHALL record a failed outcome in the History_Table.
2. IF the current date in the Schedule_Rule timezone matches an Exception_Date of the referenced Schedule_Rule, THEN THE Compute_Lambda SHALL skip the action and record a skipped outcome in the History_Table.
3. WHEN a Scheduler_Invocation is not skipped, THE Compute_Lambda SHALL select the EC2 instances matching the Schedule_Rule Tag_Selector.
4. WHERE a non-skipped Scheduler_Invocation matches no EC2 instances, THE Compute_Lambda SHALL record an outcome in the History_Table indicating that no instances were affected.
5. WHEN a Scheduler_Invocation resolves to a start action, THE Compute_Lambda SHALL start the selected EC2 instances.
6. WHEN a Scheduler_Invocation resolves to a stop action, THE Compute_Lambda SHALL stop the selected EC2 instances.
7. WHEN a scheduled action completes, THE Compute_Lambda SHALL record a per-instance action outcome in the History_Table.
8. IF an EC2 start or stop operation returns an error for an instance during a scheduled action, THEN THE Compute_Lambda SHALL record a failed outcome for that instance in the History_Table with the associated error detail while continuing to process the remaining instances.
9. IF the referenced Schedule_Rule does not exist at execution time, THEN THE Compute_Lambda SHALL record a skipped outcome in the History_Table.

### Requirement 4: Manual Start/Stop Triggers

**User Story:** As a FinOps operator, I want to start or stop instances on demand from the UI, so that I can react to unplanned needs without editing a schedule.

#### Acceptance Criteria

1. WHEN an authenticated user submits a request to `POST /api/actions` specifying a start action and a Tag_Selector, THE Compute_Lambda SHALL start the EC2 instances matching the Tag_Selector.
2. WHEN an authenticated user submits a request to `POST /api/actions` specifying a stop action and a Tag_Selector, THE Compute_Lambda SHALL stop the EC2 instances matching the Tag_Selector.
3. WHEN a Manual_Action completes, THE Compute_Lambda SHALL record a per-instance action outcome in the History_Table and return a success response summarizing the affected instances.
4. WHERE a Manual_Action Tag_Selector matches no EC2 instances, THE Compute_Lambda SHALL record an outcome indicating that no instances were affected and return a success response indicating that no instances matched.
5. IF an EC2 start or stop operation returns an error for an instance during a Manual_Action, THEN THE Compute_Lambda SHALL record a failed outcome for that instance in the History_Table with the associated error detail and return an error response.
6. IF a `POST /api/actions` request omits the action or the Tag_Selector, or specifies an action other than start or stop, THEN THE Compute_Lambda SHALL reject the request and return an error response indicating the invalid input.

### Requirement 5: EC2 Resource Selection by Tags

**User Story:** As a FinOps operator, I want to target instances by AWS tags, so that I can manage groups of resources without listing individual instance identifiers.

#### Acceptance Criteria

1. THE Scheduler_System SHALL allow a Tag_Selector to be defined using 1 to 50 AWS tag key and value criteria.
2. WHEN the Compute_Lambda evaluates a Tag_Selector, THE Compute_Lambda SHALL select every EC2 instance in the account whose tags include every key/value pair specified in the Tag_Selector.
3. IF a Tag_Selector matches no EC2 instances, THEN THE Compute_Lambda SHALL record an outcome indicating that no instances were affected.
4. IF the EC2 tag query fails, THEN THE Compute_Lambda SHALL record a failed outcome in the History_Table with the associated error detail and return an error response.

### Requirement 6: Action History with TTL

**User Story:** As a FinOps operator, I want an auditable history of scheduled and manual actions that expires automatically, so that I retain recent activity without unbounded storage cost.

#### Acceptance Criteria

1. WHEN an action outcome is recorded, THE Compute_Lambda SHALL write a record to the History_Table that includes a `ttl` attribute.
2. THE Compute_Lambda SHALL set the `ttl` attribute to the record creation time plus History_TTL_Days, expressed as an epoch timestamp in seconds.
3. THE Scheduler_System SHALL enable DynamoDB Time to Live on the History_Table `ttl` attribute.
4. WHEN an authenticated user requests the action history, THE Compute_Lambda SHALL return the History_Table records ordered from most recent to least recent.
5. THE Scheduler_System SHALL expose History_TTL_Days as the `history_ttl_days` configuration variable, accepting an integer between 1 and 365 and defaulting to 90.
6. IF the `history_ttl_days` value is outside the range 1 to 365, THEN THE Scheduler_System SHALL reject the configuration with a validation error.
7. WHEN an authenticated user requests the action history and no records exist, THE Compute_Lambda SHALL return an empty result.
8. IF writing a record to the History_Table fails, THEN THE Compute_Lambda SHALL return an error response indicating the history write failure.

### Requirement 7: Authentication and JWT Sessions

**User Story:** As a FinOps operator, I want to sign in with a username and password and receive a time-limited session token, so that only authorized people can operate the scheduler.

#### Acceptance Criteria

1. THE Scheduler_System SHALL store the username, password hash, JWT signing key, and `must_reset` flag in the Auth_Secret.
2. WHEN an authenticated login request to `POST /api/login` presents credentials that match the Auth_Secret, THE Compute_Lambda SHALL return a JWT_Token signed with HS256 using the Auth_Secret signing key.
3. THE Compute_Lambda SHALL include an expiration claim in every JWT_Token set to a lifetime between 5 minutes and 60 minutes from the time of issuance.
4. IF a login request to `POST /api/login` presents credentials that do not match the Auth_Secret, THEN THE Compute_Lambda SHALL return an authentication-failure response that indicates the credentials are invalid without disclosing whether the username exists, and SHALL NOT issue a JWT_Token.
5. THE Auth_Middleware SHALL require a valid JWT_Token for every REST_API request except `POST /api/login` and `GET /api/health`.
6. IF a protected REST_API request presents a missing, invalid, or expired JWT_Token, THEN THE Auth_Middleware SHALL reject the request with an authorization-failure response that indicates the token is missing, invalid, or expired, and SHALL NOT process the requested operation.
7. IF a login request to `POST /api/login` presents matching credentials WHILE the Auth_Secret `must_reset` flag is set to true, THEN THE Compute_Lambda SHALL return an authentication-failure response indicating a password reset is required, and SHALL NOT issue a JWT_Token.
8. WHEN the Auth_Middleware validates a JWT_Token whose expiration claim time is in the past, THE Auth_Middleware SHALL treat the token as expired and reject the request.
9. IF `POST /api/login` receives 5 or more consecutive failed login attempts for the same username within a 15-minute window, THEN THE Compute_Lambda SHALL reject further login attempts for that username for a lockout period of 15 minutes with a rate-limit failure response.

### Requirement 8: Initial Password and Password Change

**User Story:** As a FinOps operator, I want to be forced to set my own password on first login and to be able to change it later, so that the Terraform-generated initial credential is never left in place.

#### Acceptance Criteria

1. THE Terraform_Module SHALL generate an initial password and store it in the Auth_Secret with the `must_reset` flag set to true.
2. WHILE the Auth_Secret `must_reset` flag is true, THE Compute_Lambda SHALL reject access to every protected REST_API endpoint other than the password-change endpoint and return a response indicating a password change is required.
3. THE Compute_Lambda SHALL require a valid authenticated context for the `POST /api/password` endpoint.
4. WHEN an authenticated user submits a request to `POST /api/password` with a new password that meets the password rules, THE Compute_Lambda SHALL rewrite the Auth_Secret with the new password hash.
5. WHEN the Compute_Lambda rewrites the Auth_Secret with a new password, THE Compute_Lambda SHALL set the `must_reset` flag to false.
6. IF a password-change request supplies a new password shorter than 12 characters or that does not include at least one letter and one digit, THEN THE Compute_Lambda SHALL reject the request without modifying the Auth_Secret and return an error response describing the unmet password rule.

### Requirement 9: Secret Access Restriction

**User Story:** As a security owner, I want the auth secret readable only by the scheduler's Lambda role, so that credentials cannot be accessed by any other principal.

#### Acceptance Criteria

1. THE Terraform_Module SHALL attach a resource policy to the Auth_Secret that allows the Compute_Lambda execution role to perform read actions to retrieve the secret value.
2. THE Terraform_Module SHALL attach a resource policy to the Auth_Secret that explicitly denies all read and management actions to every principal other than the Compute_Lambda execution role.
3. IF a principal other than the Compute_Lambda execution role attempts to retrieve the Auth_Secret value, THEN THE Auth_Secret SHALL deny the request, return an access-denied response indicating the principal is not authorized, and leave the secret value unchanged and unexposed.
4. WHEN the Terraform_Module applies the Auth_Secret resource policy, THE Terraform_Module SHALL grant read access to exactly 1 principal, the Compute_Lambda execution role.

### Requirement 10: Single Lambda Serving API and SPA

**User Story:** As an operator, I want one Lambda to serve both the API and the web app, so that the solution stays simple and low-cost.

#### Acceptance Criteria

1. WHEN the Compute_Lambda receives an invocation, THE Compute_Lambda SHALL classify it as an HTTP_Invocation or a Scheduler_Invocation based on the invocation payload within 500 milliseconds.
2. WHEN the Compute_Lambda receives an HTTP_Invocation for a path under `/api/`, THE Compute_Lambda SHALL route the request to the REST_API handler.
3. WHEN the Compute_Lambda receives an HTTP_Invocation for a path that is not under `/api/` and does not match a static asset, THE Compute_Lambda SHALL return the Web_UI `index.html` content with an HTML content type.
4. WHEN the Compute_Lambda receives an HTTP_Invocation for a path that matches a bundled static asset, THE Compute_Lambda SHALL return that static asset with its corresponding content type.
5. WHEN the Compute_Lambda receives a Scheduler_Invocation, THE Compute_Lambda SHALL route the payload to the scheduled-execution handler.
6. IF the Compute_Lambda receives an invocation whose payload matches neither an HTTP_Invocation nor a Scheduler_Invocation, THEN THE Compute_Lambda SHALL reject the invocation without routing it and return an error outcome.
7. IF the REST_API handler raises an unhandled error, THEN THE Compute_Lambda SHALL return an error response rather than exposing internal error detail.

### Requirement 11: DynamoDB State Tables

**User Story:** As an operator, I want the scheduler state stored in dedicated DynamoDB tables, so that rules, history, and configuration are persisted durably and cheaply.

#### Acceptance Criteria

1. THE Terraform_Module SHALL provision the Rules_Table, the History_Table, and the Config_Table in DynamoDB.
2. THE Terraform_Module SHALL define the History_Table with a `ttl` attribute designated for Time to Live such that History records are automatically expired after a configurable retention period between 1 and 365 days, defaulting to 90 days.
3. WHEN the Compute_Lambda reads or writes Schedule_Rule data, THE Compute_Lambda SHALL use the Rules_Table.
4. WHEN the Compute_Lambda reads or writes Scheduler_System configuration, THE Compute_Lambda SHALL use the Config_Table.
5. IF a read or write operation against the Rules_Table, the History_Table, or the Config_Table fails, THEN THE Compute_Lambda SHALL retry the operation up to 3 times before returning an error indicating the persistence failure, leaving the affected record unmodified.

### Requirement 12: Private Network Exposure

**User Story:** As a security owner, I want the scheduler reachable only from inside the private network, so that it has zero public internet exposure.

#### Acceptance Criteria

1. THE Terraform_Module SHALL deploy the REST_API as an API Gateway REST API of type PRIVATE.
2. THE Terraform_Module SHALL create a VPC_Endpoint for `execute-api` in the provided subnets, accepting 1 to 6 subnet identifiers.
3. THE Terraform_Module SHALL attach a resource policy to the REST_API that allows invocation only when the request originates from the VPC_Endpoint identifier.
4. THE Terraform_Module SHALL attach a resource policy to the REST_API that denies invocation that does not originate from the VPC_Endpoint identifier.
5. THE Terraform_Module SHALL create a Route53 private hosted zone entry and a custom domain name for the REST_API using a regional ACM certificate.
6. THE Terraform_Module SHALL create a domain name access association between the REST_API custom domain and the VPC_Endpoint.
7. THE Terraform_Module SHALL accept the existing VPC identifier and subnet identifiers as the `vpc_id` and `subnet_ids` input variables.
8. IF `vpc_id` is empty or `subnet_ids` contains fewer than 1 or more than 6 entries, THEN THE Terraform_Module SHALL fail validation with an error indicating the invalid network input.

### Requirement 13: Optional Bastion Access

**User Story:** As an operator without VPN access, I want an optional bastion reachable through SSM, so that I can reach the private UI without a VPN or Direct Connect connection.

#### Acceptance Criteria

1. THE Terraform_Module SHALL expose an `enable_bastion_access` boolean input variable that defaults to false.
2. WHERE `enable_bastion_access` is true, THE Terraform_Module SHALL create a t4g.nano Amazon Linux 2023 arm64 Bastion_Instance in a private subnet without a public IP address.
3. WHERE `enable_bastion_access` is true, THE Terraform_Module SHALL attach an instance profile to the Bastion_Instance that permits SSM Session Manager access.
4. WHERE `enable_bastion_access` is false, THE Terraform_Module SHALL create no Bastion_Instance.
5. IF `enable_bastion_access` is set to a value that is not a boolean, THEN THE Terraform_Module SHALL fail validation with an error indicating the invalid input.

### Requirement 14: Reusable Terraform Module and Terragrunt Consumption

**User Story:** As a platform engineer, I want a reusable Terraform module consumable through Terragrunt with scaffolding support, so that I can deploy the scheduler per account consistently.

#### Acceptance Criteria

1. THE Terraform_Module SHALL be organized with a flat structure at the repository root, with all module source files residing directly at the root level rather than in nested subdirectories.
2. THE Terraform_Module SHALL declare a required Terraform version constraint of ">= 1.16, < 2.0".
3. THE Terraform_Module SHALL pin each declared provider to a version constraint specifying both a minimum version (inclusive) and an upper bound (exclusive).
4. IF a declared provider lacks a version constraint, THEN THE Terraform_Module SHALL fail initialization with an error indicating the missing provider version constraint.
5. THE Scheduler_System SHALL include a `.boilerplate/boilerplate.yml` file and a `terragrunt.hcl` file at the repository root that are processable by `terragrunt scaffold` without error.
6. WHEN `terragrunt scaffold` is executed against the module, THE Scheduler_System SHALL generate the scaffolded output files without error.
7. THE Scheduler_System SHALL include an `examples/complete` directory containing a `terragrunt.hcl` file that references the module and specifies all required input variables.
8. THE Scheduler_System SHALL document a required Terragrunt version constraint of ">= 1.1, < 2.0".

### Requirement 15: CI/CD Pull Request Gate and Registry Publication

**User Story:** As a maintainer, I want pull requests validated and merges auto-released to the public registry, so that quality is enforced and consumers can pin published versions.

#### Acceptance Criteria

1. WHEN a pull request targets the main branch, THE CI_Pipeline SHALL run `terraform fmt -check`, `terraform validate`, `tflint`, and a build of the Compute_Lambda deployment package.
2. IF any pull request gate check fails, THEN THE CI_Pipeline SHALL report a failing status that blocks the merge of the pull request.
3. WHEN all pull request gate checks pass, THE CI_Pipeline SHALL report a passing status for the pull request.
4. WHEN a change is merged to the main branch, THE CI_Pipeline SHALL derive a semantic-version and create a git tag of the form `vX.Y.Z`.
5. WHEN a semantic-version git tag is created on the main branch, THE CI_Pipeline SHALL create a GitHub Release for that tag to publish the Terraform_Module to the Terraform_Registry under the name `terraform-aws-finops-scheduler`.
6. IF publication of the GitHub Release fails, THEN THE CI_Pipeline SHALL report a failing status indicating the release publication failure.
7. THE CI_Pipeline SHALL exclude unit tests from the pull request gate checks.
