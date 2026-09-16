###############################################################################
# DynamoDB state tables (Req 6.3, 11.1, 11.2).
# All tables are on-demand (PAY_PER_REQUEST) for scale-to-zero cost.
#
# NOTE: hash_key / range_key are used deliberately rather than the newer
# key_schema block. On the current aws provider 6.x, key_schema has an open
# defect (hashicorp/terraform-provider-aws#46335) causing permanent state drift
# and forcing GSI replacement. hash_key/range_key only emit a forward-looking
# deprecation warning and remain the stable, correct choice until key_schema is
# fixed; revisit when that issue is resolved.
###############################################################################

# rules table — PK rule_id (String, UUID).
resource "aws_dynamodb_table" "rules" {
  name         = local.rules_table_name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "rule_id"

  attribute {
    name = "rule_id"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }

  tags = merge(local.common_tags, { "Name" = local.rules_table_name })
}

# history table — PK event_id (String), recency GSI, TTL on `ttl`.
resource "aws_dynamodb_table" "history" {
  name         = local.history_table_name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "event_id"

  attribute {
    name = "event_id"
    type = "S"
  }

  # GSI partition key: a constant value so all events share one partition,
  # letting the range key (timestamp) drive most-recent-first ordering (Req 6.4).
  attribute {
    name = "gsi_recency_pk"
    type = "S"
  }

  attribute {
    name = "timestamp"
    type = "S"
  }

  global_secondary_index {
    name            = local.history_recency_index
    hash_key        = "gsi_recency_pk"
    range_key       = "timestamp"
    projection_type = "ALL"
  }

  # Automatic expiration of history records (Req 6.1, 6.2, 6.3, 11.2).
  ttl {
    attribute_name = "ttl"
    enabled        = true
  }

  point_in_time_recovery {
    enabled = true
  }

  tags = merge(local.common_tags, { "Name" = local.history_table_name })
}

# config table — PK key (String).
resource "aws_dynamodb_table" "config" {
  name         = local.config_table_name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "key"

  attribute {
    name = "key"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }

  tags = merge(local.common_tags, { "Name" = local.config_table_name })
}
