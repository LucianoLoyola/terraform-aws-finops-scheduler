###############################################################################
# Auth_Secret: username, password hash, JWT signing key, and must_reset flag
# (Req 7.1, 8.1, 9.1, 9.2, 9.4).
#
# NOTE on bootstrap (design rationale):
#   Terraform cannot compute a bcrypt hash natively. We therefore generate a
#   random initial password and write it with must_reset = true. The Lambda
#   forces a password change on first use (Req 8.2) and rehashes with bcrypt at
#   that point. The `password_hash` field below is a placeholder until the first
#   password change occurs; the initial random password is what the operator
#   uses once, and it is guaranteed to be rotated before the tool is usable.
###############################################################################

# Initial (temporary) password — rotated on first login via must_reset.
resource "random_password" "initial" {
  length           = 24
  special          = true
  override_special = "!#$%*-_=+"
}

# HS256 JWT signing key (Req 7.2).
resource "random_password" "jwt_signing_key" {
  length  = 64
  special = false
}

resource "aws_secretsmanager_secret" "auth" {
  name        = local.secret_name
  description = "AWS-FinOps-Scheduler operator credentials, JWT signing key, and reset flag."
  tags        = local.common_tags
}

resource "aws_secretsmanager_secret_version" "auth" {
  secret_id = aws_secretsmanager_secret.auth.id

  secret_string = jsonencode({
    username = "ops"
    # Placeholder: Terraform cannot bcrypt-hash. The initial plaintext password
    # is stored so the operator can perform the forced first-login reset, after
    # which the Lambda writes a real bcrypt hash and clears must_reset.
    password_hash    = "PLACEHOLDER_SET_ON_FIRST_LOGIN"
    initial_password = random_password.initial.result
    jwt_signing_key  = random_password.jwt_signing_key.result
    must_reset       = true
  })
}

# ---------------------------------------------------------------------------
# Resource policy: Allow ONLY the Lambda execution role (exactly 1 principal,
# Req 9.1, 9.4) + explicit Deny for every other principal (Req 9.2, 9.3).
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "auth_secret" {
  statement {
    sid    = "AllowLambdaRoleOnly"
    effect = "Allow"
    actions = [
      "secretsmanager:GetSecretValue",
      "secretsmanager:PutSecretValue",
    ]
    resources = ["*"]

    principals {
      type        = "AWS"
      identifiers = [aws_iam_role.lambda.arn]
    }
  }

  statement {
    sid    = "DenyEveryoneElse"
    effect = "Deny"
    actions = [
      "secretsmanager:GetSecretValue",
      "secretsmanager:PutSecretValue",
      "secretsmanager:DescribeSecret",
      "secretsmanager:DeleteSecret",
      "secretsmanager:UpdateSecret",
      "secretsmanager:RestoreSecret",
      "secretsmanager:GetResourcePolicy",
      "secretsmanager:PutResourcePolicy",
      "secretsmanager:DeleteResourcePolicy",
    ]
    resources = ["*"]

    principals {
      type        = "AWS"
      identifiers = ["*"]
    }

    # Deny applies to every principal whose ARN is not the Lambda role.
    condition {
      test     = "ArnNotEquals"
      variable = "aws:PrincipalArn"
      values   = [aws_iam_role.lambda.arn]
    }
  }
}

# Gated by var.enable_secret_resource_policy (default true). AWS rejects
# PutResourcePolicy with "This resource policy will not allow you to manage
# this secret in the future" in accounts where the Lambda role is the only
# principal left with access and there is no separate break-glass/org-admin
# role — e.g. a personal/sandbox account whose AdministratorAccess role is
# itself not the Lambda role. Set the variable to false in that situation
# (see variable description and docs/blog-assets/logs for the finding from a
# real deployment test). In an account with a management-account break-glass
# role distinct from the Lambda role, leave the default (true) enabled.
resource "aws_secretsmanager_secret_policy" "auth" {
  count               = var.enable_secret_resource_policy ? 1 : 0
  secret_arn          = aws_secretsmanager_secret.auth.arn
  block_public_policy = true
  policy              = data.aws_iam_policy_document.auth_secret.json
}
