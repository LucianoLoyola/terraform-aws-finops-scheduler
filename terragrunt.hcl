# Root Terragrunt entry for the AWS-FinOps-Scheduler module (Req 14.5).
#
# This file lets the flat module at the repository root be consumed and
# scaffolded via Terragrunt. Requires Terragrunt ">= 1.1, < 2.0" (Req 14.8).
#
# `terragrunt scaffold` uses .boilerplate/boilerplate.yml + .boilerplate/terragrunt.hcl
# to generate a consumer configuration.

terraform {
  source = "${get_terragrunt_dir()}"
}

# Example inputs; real deployments override these (see examples/complete).
inputs = {
  name_prefix = "finops-scheduler"
}
