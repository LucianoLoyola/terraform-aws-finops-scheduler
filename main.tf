###############################################################################
# Locals and shared data sources wiring the module together.
###############################################################################

data "aws_caller_identity" "current" {}

data "aws_region" "current" {}

data "aws_partition" "current" {}

locals {
  # Prefer the explicit region variable; otherwise fall back to the provider region.
  region     = var.region != "" ? var.region : data.aws_region.current.region
  account_id = data.aws_caller_identity.current.account_id
  partition  = data.aws_partition.current.partition

  name_prefix = var.name_prefix

  # DynamoDB table names.
  rules_table_name   = "${local.name_prefix}-rules"
  history_table_name = "${local.name_prefix}-history"
  config_table_name  = "${local.name_prefix}-config"

  # Name of the recency GSI on the history table.
  history_recency_index = "history-recency-index"

  # EventBridge Scheduler group name.
  scheduler_group_name = "${local.name_prefix}-schedules"

  # Secrets Manager secret name.
  secret_name = "${local.name_prefix}-auth"

  common_tags = merge(
    {
      "Project"   = "aws-finops-scheduler"
      "ManagedBy" = "terraform"
    },
    var.tags,
  )
}
