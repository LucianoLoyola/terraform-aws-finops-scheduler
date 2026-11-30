# Setup runbook

Step-by-step guide to deploy AWS-FinOps-Scheduler in an AWS account, reach the
UI, and tear it down. For day-to-day use of the UI see the
[User guide](./USER_GUIDE.md); for local development without AWS see
[Local testing](./LOCAL_TESTING.md).

## 0. What gets deployed

| Component | Resource | Cost model |
|---|---|---|
| API + UI + scheduler executor | 1 Lambda function | per request ([pricing](https://aws.amazon.com/lambda/pricing/)) |
| Rules, history (TTL), config | 3 DynamoDB tables, on-demand | per request + storage ([pricing](https://aws.amazon.com/dynamodb/pricing/on-demand/)) |
| One schedule per rule | EventBridge Scheduler group | per invocation ([pricing](https://aws.amazon.com/eventbridge/pricing/)) |
| Operator credential + JWT key | 1 Secrets Manager secret | per secret/month ([pricing](https://aws.amazon.com/secrets-manager/pricing/)) |
| Private exposure | Private API Gateway + `execute-api` VPC interface endpoint + private custom domain | **endpoint billed per hour and per AZ** ([PrivateLink pricing](https://aws.amazon.com/privatelink/pricing/)) |
| Optional access without VPN | `t4g.nano` bastion with SSM (`enable_bastion_access`) | per hour ([EC2 pricing](https://aws.amazon.com/ec2/pricing/on-demand/)) |

Everything scales to zero except the VPC interface endpoint, the secret and
the optional bastion. Check the linked pricing pages for your region.

## 1. Prerequisites

- An existing **VPC** and **1–6 subnets** (the module does not create them).
- A way into that VPC: **VPN / Direct Connect**, or the optional **SSM
  bastion**.
- A **Route53 private hosted zone** associated with the VPC.
- A **`domain_name` you can validate publicly** — see
  [Known limitations](#known-limitations).
- Tooling: Terraform `>= 1.16, < 2.0` (Terragrunt `>= 1.1, < 2.0` optional),
  Node `>= 20`, Python `>= 3.11`, AWS CLI v2.
- IAM permissions to create the resources above.

## 2. Build the Lambda package

```bash
scripts/build.sh        # builds the SPA, vendors Python deps -> .build/lambda.zip
```

## 3. Configure and deploy

Plain Terraform, from the [Terraform Registry](https://registry.terraform.io/modules/LucianoLoyola/finops-scheduler/aws/latest):

```hcl
module "finops_scheduler" {
  source  = "LucianoLoyola/finops-scheduler/aws"
  version = "~> 0.1"

  name_prefix     = "finops-scheduler"
  vpc_id          = "vpc-0123456789abcdef0"
  subnet_ids      = ["subnet-aaa", "subnet-bbb"]
  internal_cidr   = "10.0.0.0/16"
  domain_name     = "finops-scheduler.internal.example.com"
  hosted_zone_id  = "Z0123456789ABCDEFGHIJ"
  lambda_zip_path = "${path.root}/lambda.zip"

  history_ttl_days      = 90
  enable_bastion_access = false
}
```

Or Terragrunt: copy [`examples/complete/terragrunt.hcl`](../examples/complete/terragrunt.hcl)
and replace the placeholders.

```bash
terraform init
terraform plan -out=finops.tfplan
terraform apply finops.tfplan
```

### Choosing `enable_secret_resource_policy`

By default the secret gets a resource policy that allows **only** the Lambda
role and explicitly denies everyone else. AWS rejects that policy if it would
lock out the caller managing it
([Secrets Manager resource policies](https://docs.aws.amazon.com/secretsmanager/latest/userguide/auth-and-access_resource-policies.html)).

- Organization with a separate break-glass/admin role → keep `true`.
- Personal or sandbox account where the deploying admin is the only principal
  → set `false`.

## 4. Get the initial password

```bash
aws secretsmanager get-secret-value --secret-id <name_prefix>-auth \
  --query SecretString --output text | jq -r .initial_password
```

The user is `ops`. The first login forces a password change (see the
[User guide](./USER_GUIDE.md#1-first-login-and-forced-password-change)).

## 5. Reach the UI

### Over VPN / Direct Connect (recommended)

Browse to `https://<domain_name>`. The private hosted zone resolves it to the
private custom domain behind the VPC endpoint.

### Without VPN: SSM bastion

Set `enable_bastion_access = true`, apply, then forward a local port through
SSM Session Manager ([port forwarding to remote hosts](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-sessions-start.html#sessions-remote-port-forwarding)):

```bash
aws ssm start-session \
  --target "$(terraform output -raw bastion_instance_id)" \
  --document-name AWS-StartPortForwardingSessionToRemoteHost \
  --parameters '{"host":["<vpc-endpoint-dns>"],"portNumber":["443"],"localPortNumber":["8443"]}'
```

Open `https://localhost:8443` sending `Host: <domain_name>` (for example via an
`/etc/hosts` entry). Requires the
[Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html).

## 6. Verify end to end

1. Tag a non-critical instance, e.g. `finops-schedule=office-hours`.
2. In **Instances**, run **Stop matching** with that tag → the instance moves
   to `stopping`/`stopped` and History shows a `manual` entry.
3. In **Rules**, create a `start` rule for the same tag a few minutes ahead →
   when it fires, History shows a `scheduled` entry with actor `scheduler`.
4. Check the Lambda logs in CloudWatch (`/aws/lambda/<name_prefix>-app`) if
   something does not happen.

## 7. Tear down

```bash
terraform destroy
```

The secret enters Secrets Manager's scheduled-deletion window. Schedules that
the app created belong to the module's schedule group and are removed with it.

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `apply` hangs on `aws_acm_certificate.this` | The certificate cannot be DNS-validated. See [Known limitations](#known-limitations). |
| `AccessDenied` mentioning a Service Control Policy | Your organization restricts regions or services; deploy in an allowed region. |
| `PutResourcePolicy` rejected for the secret | Set `enable_secret_resource_policy = false` (see step 3). |
| Login always fails with the generated password | Use the latest version: older builds compared against Terraform's placeholder hash. |
| Rules saved but nothing happens | Rule disabled, today is an exception date, timezone mismatch, or the tag selector matches no instance. Check History and the Lambda logs. |

## Known limitations

- **Custom domain certificate.** The module requests an ACM certificate with
  DNS validation but does **not** create the validation CNAME records; you must
  add them yourself in your DNS
  ([ACM DNS validation](https://docs.aws.amazon.com/acm/latest/userguide/dns-validation.html)).
  In our tests, a name that only existed in a Route53 private hosted zone
  (`*.internal`) never validated and `apply` hung on the certificate until it
  failed. Use a subdomain of a public domain you own and create the validation
  CNAME in its public zone. Making the custom domain optional
  (`enable_custom_domain`) is on the roadmap.
- **Validated scope.** The application core (Lambda API + SPA, DynamoDB,
  Secrets Manager, EventBridge Scheduler, EC2 start/stop by tags) has been
  validated end to end in a real AWS account. The private network layer
  (custom domain + bastion tunnel) has not yet been validated end to end.
- **EC2 only** for now; see the [roadmap](../README.md#roadmap).
