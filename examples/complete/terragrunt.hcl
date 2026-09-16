# Complete example consuming the AWS-FinOps-Scheduler module (Req 14.7).
# Specifies every required input with sample values.
#
# Requires Terragrunt ">= 1.1, < 2.0" (Req 14.8) and Terraform ">= 1.16, < 2.0".

terraform {
  # References the flat module at the repository root.
  source = "../../"
}

inputs = {
  name_prefix = "finops-scheduler"
  region      = "eu-west-1"

  # Existing network (supplied by the consumer; the module does not create it).
  vpc_id        = "vpc-0123456789abcdef0"
  subnet_ids    = ["subnet-0123456789abcdef0", "subnet-0123456789abcdef1"]
  internal_cidr = "10.0.0.0/16"

  # Private DNS.
  domain_name    = "finops-scheduler.example.com"
  hosted_zone_id = "Z0123456789ABCDEFGHIJ"

  # Behavior.
  history_ttl_days      = 90
  enable_bastion_access = false

  tags = {
    Environment = "prod"
    Owner       = "finops"
  }
}
