# Complete example — AWS-FinOps-Scheduler

This example consumes the flat `terraform-aws-finops-scheduler` module at the
repository root through Terragrunt, supplying every required input.

## Prerequisites

- An existing VPC (`vpc_id`) and 1–6 subnets (`subnet_ids`).
- A Route53 **private** hosted zone associated with that VPC (`hosted_zone_id`).
- A domain name served by the private custom domain (`domain_name`).
- Terraform `>= 1.16, < 2.0` and Terragrunt `>= 1.1, < 2.0`.

## Usage

Update the placeholder values in `terragrunt.hcl` (VPC, subnets, hosted zone,
domain) to match your account, then:

```bash
export PATH="$HOME/.local/bin:$PATH"

# Validate the HCL.
terragrunt hclfmt --check
terragrunt hcl validate

# Plan / apply (requires AWS credentials and a built Lambda artifact).
terragrunt plan
terragrunt apply
```

> The Lambda deployment package is produced by the build step (`scripts/build.sh`,
> Task 17). Until it exists, the module packages a placeholder artifact so that
> `terraform validate` and `plan` succeed offline.

## Inputs shown

| Variable | Example |
|----------|---------|
| `vpc_id` | `vpc-0123456789abcdef0` |
| `subnet_ids` | `["subnet-...0", "subnet-...1"]` |
| `internal_cidr` | `10.0.0.0/16` |
| `domain_name` | `finops-scheduler.example.com` |
| `hosted_zone_id` | `Z0123456789ABCDEFGHIJ` |
| `history_ttl_days` | `90` |
| `enable_bastion_access` | `false` |
