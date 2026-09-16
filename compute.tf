###############################################################################
# Compute_Lambda: the single Lambda serving the REST API, the SPA, and the
# scheduled executor, plus its least-privilege execution role (Req 11.1).
###############################################################################

# ---------------------------------------------------------------------------
# Deployment package.
#
# The real artifact (backend Python + built SPA) is produced by the build step
# (Task 17 / scripts/build.sh). When var.lambda_zip_path is empty or points at a
# missing file we generate a minimal placeholder zip from an inline stub so that
# `terraform validate`/`plan` succeed offline without a pre-built bundle.
# ---------------------------------------------------------------------------
locals {
  lambda_zip_provided = var.lambda_zip_path != "" && fileexists(var.lambda_zip_path)
  lambda_filename     = local.lambda_zip_provided ? var.lambda_zip_path : data.archive_file.lambda_stub[0].output_path
  lambda_source_hash  = local.lambda_zip_provided ? filebase64sha256(var.lambda_zip_path) : data.archive_file.lambda_stub[0].output_base64sha256

  lambda_function_name = "${local.name_prefix}-app"
}

data "archive_file" "lambda_stub" {
  count       = local.lambda_zip_provided ? 0 : 1
  type        = "zip"
  output_path = "${path.module}/.build/lambda_stub.zip"

  source {
    # Placeholder handler; the real handler.lambda_handler is packaged by Task 17.
    content  = <<-PY
      def lambda_handler(event, context):
          raise RuntimeError("placeholder artifact - build via scripts/build.sh (Task 17)")
    PY
    filename = "handler.py"
  }
}

# ---------------------------------------------------------------------------
# Execution role (least privilege).
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  name               = "${local.name_prefix}-lambda"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
  tags               = local.common_tags
}

# CloudWatch Logs for the function's own log group.
resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${local.lambda_function_name}"
  retention_in_days = var.log_retention_days
  tags              = local.common_tags
}

data "aws_iam_policy_document" "lambda_permissions" {
  # EC2: tag resolution + start/stop (Req 5.2, 3.5, 3.6, 4.1, 4.2).
  statement {
    sid    = "EC2Describe"
    effect = "Allow"
    actions = [
      "ec2:DescribeInstances",
      "ec2:DescribeTags",
    ]
    resources = ["*"] # EC2 Describe* does not support resource-level scoping.
  }

  statement {
    sid    = "EC2StartStop"
    effect = "Allow"
    actions = [
      "ec2:StartInstances",
      "ec2:StopInstances",
    ]
    resources = ["arn:${local.partition}:ec2:${local.region}:${local.account_id}:instance/*"]
  }

  # DynamoDB item actions scoped to the three tables + the history GSI (Req 11.1).
  statement {
    sid    = "DynamoDBItemActions"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:DeleteItem",
      "dynamodb:Query",
      "dynamodb:Scan",
    ]
    resources = [
      aws_dynamodb_table.rules.arn,
      aws_dynamodb_table.history.arn,
      aws_dynamodb_table.config.arn,
      "${aws_dynamodb_table.history.arn}/index/${local.history_recency_index}",
    ]
  }

  # EventBridge Scheduler CRUD scoped to the module's schedule group.
  statement {
    sid    = "SchedulerCrud"
    effect = "Allow"
    actions = [
      "scheduler:CreateSchedule",
      "scheduler:UpdateSchedule",
      "scheduler:DeleteSchedule",
      "scheduler:GetSchedule",
    ]
    resources = [
      "arn:${local.partition}:scheduler:${local.region}:${local.account_id}:schedule/${local.scheduler_group_name}/*",
    ]
  }

  # Passing the scheduler invocation role to EventBridge Scheduler.
  statement {
    sid       = "SchedulerPassRole"
    effect    = "Allow"
    actions   = ["iam:PassRole"]
    resources = [aws_iam_role.scheduler.arn]

    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["scheduler.amazonaws.com"]
    }
  }

  # Secrets Manager access to the Auth_Secret only (Req 9.1).
  statement {
    sid    = "AuthSecretAccess"
    effect = "Allow"
    actions = [
      "secretsmanager:GetSecretValue",
      "secretsmanager:PutSecretValue",
    ]
    resources = [aws_secretsmanager_secret.auth.arn]
  }

  # CloudWatch Logs for the function log group.
  statement {
    sid    = "Logs"
    effect = "Allow"
    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = ["${aws_cloudwatch_log_group.lambda.arn}:*"]
  }
}

resource "aws_iam_role_policy" "lambda" {
  name   = "${local.name_prefix}-lambda-permissions"
  role   = aws_iam_role.lambda.id
  policy = data.aws_iam_policy_document.lambda_permissions.json
}

# ---------------------------------------------------------------------------
# Function.
# ---------------------------------------------------------------------------
resource "aws_lambda_function" "app" {
  function_name = local.lambda_function_name
  role          = aws_iam_role.lambda.arn
  runtime       = "python3.13"
  handler       = "handler.lambda_handler"
  filename      = local.lambda_filename

  source_code_hash = local.lambda_source_hash

  memory_size = var.lambda_memory_size
  timeout     = var.lambda_timeout

  environment {
    variables = {
      RULES_TABLE                 = aws_dynamodb_table.rules.name
      HISTORY_TABLE               = aws_dynamodb_table.history.name
      HISTORY_RECENCY_INDEX       = local.history_recency_index
      CONFIG_TABLE                = aws_dynamodb_table.config.name
      AUTH_SECRET_ID              = aws_secretsmanager_secret.auth.arn
      SCHEDULER_TARGET_LAMBDA_ARN = "arn:${local.partition}:lambda:${local.region}:${local.account_id}:function:${local.lambda_function_name}"
      SCHEDULER_ROLE_ARN          = aws_iam_role.scheduler.arn
      SCHEDULER_GROUP_NAME        = local.scheduler_group_name
      HISTORY_TTL_DAYS            = tostring(var.history_ttl_days)
    }
  }

  depends_on = [
    aws_iam_role_policy.lambda,
    aws_cloudwatch_log_group.lambda,
  ]

  tags = local.common_tags
}
