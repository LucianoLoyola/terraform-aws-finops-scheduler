###############################################################################
# Input variables for the AWS-FinOps-Scheduler Terraform module.
###############################################################################

variable "name_prefix" {
  description = "Prefix applied to all resource names created by the module."
  type        = string
  default     = "finops-scheduler"

  validation {
    condition     = length(trimspace(var.name_prefix)) > 0
    error_message = "name_prefix must not be empty."
  }
}

variable "region" {
  description = "AWS region where the module is deployed. When empty, the provider's configured region is used to build service names."
  type        = string
  default     = ""
}

variable "vpc_id" {
  description = "Identifier of the existing VPC in which the private endpoint and (optional) bastion are deployed. The module does not create the VPC."
  type        = string

  validation {
    condition     = length(trimspace(var.vpc_id)) > 0
    error_message = "vpc_id must not be empty (Req 12.7, 12.8)."
  }
}

variable "subnet_ids" {
  description = "Existing subnet identifiers used for the execute-api VPC interface endpoint and the optional bastion. Accepts 1 to 6 subnets (Req 12.2, 12.8)."
  type        = list(string)

  validation {
    condition     = length(var.subnet_ids) >= 1 && length(var.subnet_ids) <= 6
    error_message = "subnet_ids must contain between 1 and 6 subnet identifiers (Req 12.2, 12.8)."
  }
}

variable "internal_cidr" {
  description = "CIDR block allowed to reach the execute-api VPC interface endpoint on port 443 (typically the VPC or on-prem private range)."
  type        = string
  default     = "10.0.0.0/8"

  validation {
    condition     = can(cidrhost(var.internal_cidr, 0))
    error_message = "internal_cidr must be a valid CIDR block."
  }
}

variable "history_ttl_days" {
  description = "Number of days after which history records expire via DynamoDB TTL (Req 6.5, 6.6). Integer between 1 and 365."
  type        = number
  default     = 90

  validation {
    condition     = var.history_ttl_days >= 1 && var.history_ttl_days <= 365 && floor(var.history_ttl_days) == var.history_ttl_days
    error_message = "history_ttl_days must be an integer between 1 and 365 (Req 6.5, 6.6)."
  }
}

variable "enable_bastion_access" {
  description = "When true, provisions an optional SSM-accessible bastion for reaching the private UI without VPN/Direct Connect (Req 13.1). Must be a boolean (Req 13.5)."
  type        = bool
  default     = false
}

variable "domain_name" {
  description = "Fully-qualified private domain name served by the API Gateway custom domain (e.g. finops-scheduler.example.com)."
  type        = string
  default     = "finops-scheduler.example.com"

  validation {
    condition     = length(trimspace(var.domain_name)) > 0
    error_message = "domain_name must not be empty."
  }
}

variable "hosted_zone_id" {
  description = "Identifier of the existing Route53 private hosted zone in which the alias record is created. Provide this OR hosted_zone_name."
  type        = string
  default     = ""
}

variable "hosted_zone_name" {
  description = "Name of the existing Route53 private hosted zone (e.g. example.com). Used to look up the zone when hosted_zone_id is not supplied."
  type        = string
  default     = ""
}

variable "lambda_zip_path" {
  description = "Path to the Lambda deployment package (.zip). The real artifact is produced by the build/packaging step (Task 17); a generated stub is used when the file is absent so that validate/plan work offline."
  type        = string
  default     = ""
}

variable "lambda_memory_size" {
  description = "Memory (MB) allocated to the Compute_Lambda."
  type        = number
  default     = 512

  validation {
    condition     = var.lambda_memory_size >= 128 && var.lambda_memory_size <= 10240
    error_message = "lambda_memory_size must be between 128 and 10240 MB."
  }
}

variable "lambda_timeout" {
  description = "Timeout (seconds) for the Compute_Lambda. Must accommodate the 10s rule-load budget plus EC2/scheduler calls."
  type        = number
  default     = 30

  validation {
    condition     = var.lambda_timeout >= 3 && var.lambda_timeout <= 900
    error_message = "lambda_timeout must be between 3 and 900 seconds."
  }
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention (days) for the Lambda log group."
  type        = number
  default     = 30
}

variable "tags" {
  description = "Additional tags merged onto every taggable resource created by the module."
  type        = map(string)
  default     = {}
}

variable "enable_secret_resource_policy" {
  description = <<-EOT
    Whether to attach the Allow-only-Lambda-role + explicit-Deny resource
    policy to the Auth_Secret (Req 9.1, 9.2, 9.4). Defaults to true.

    Set to false in accounts where the policy would lock out the only
    available administrative principal (e.g. a personal/sandbox account with
    no separate break-glass role from the account's AdministratorAccess).
    AWS rejects PutResourcePolicy with "This resource policy will not allow
    you to manage this secret in the future" in that situation. In an
    organization with a management-account break-glass role distinct from
    the Lambda execution role, leave this enabled.
  EOT
  type        = bool
  default     = true
}
