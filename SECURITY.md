# Security Policy

## Reporting a vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, use [GitHub's private vulnerability reporting](../../security/advisories/new)
for this repository, or contact the maintainer directly. Include:

- A description of the vulnerability and its potential impact.
- Steps to reproduce (if applicable).
- The affected version/commit.

We aim to acknowledge reports within a few days.

## Scope

This project deploys infrastructure with access to EC2 start/stop, an
operator credential in Secrets Manager, and a JWT-authenticated API. Reports
involving any of the following are in scope:

- Authentication/authorization bypass (JWT handling, `must_reset` bootstrap,
  the Secrets Manager resource policy).
- Privilege escalation via the Terraform module's IAM policies.
- Injection or SSRF in the backend API.
- Secrets or credentials leaking into logs, responses, or build artifacts.

## Supported versions

Only the latest released tag receives security fixes.
