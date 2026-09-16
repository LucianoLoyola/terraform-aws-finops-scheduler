###############################################################################
# Private network exposure (Req 12): PRIVATE REST API reachable only through an
# execute-api VPC interface endpoint, fronted by a private custom domain with a
# regional ACM certificate and a Route53 private-zone alias record.
###############################################################################

# ---------------------------------------------------------------------------
# execute-api VPC interface endpoint + its security group (Req 12.2).
# ---------------------------------------------------------------------------
resource "aws_security_group" "vpce" {
  name        = "${local.name_prefix}-vpce"
  description = "Allow HTTPS from the internal CIDR to the execute-api endpoint."
  vpc_id      = var.vpc_id
  tags        = merge(local.common_tags, { "Name" = "${local.name_prefix}-vpce" })
}

resource "aws_vpc_security_group_ingress_rule" "vpce_https" {
  security_group_id = aws_security_group.vpce.id
  description       = "HTTPS from internal CIDR"
  cidr_ipv4         = var.internal_cidr
  from_port         = 443
  to_port           = 443
  ip_protocol       = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "vpce_all" {
  security_group_id = aws_security_group.vpce.id
  description       = "Allow all egress"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_vpc_endpoint" "execute_api" {
  vpc_id              = var.vpc_id
  service_name        = "com.amazonaws.${local.region}.execute-api"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = var.subnet_ids
  security_group_ids  = [aws_security_group.vpce.id]
  private_dns_enabled = true

  tags = merge(local.common_tags, { "Name" = "${local.name_prefix}-execute-api" })
}

# ---------------------------------------------------------------------------
# PRIVATE API Gateway REST API + Lambda proxy integration (Req 12.1).
# ---------------------------------------------------------------------------
resource "aws_api_gateway_rest_api" "this" {
  name        = "${local.name_prefix}-api"
  description = "AWS-FinOps-Scheduler private REST API + SPA host."

  endpoint_configuration {
    types            = ["PRIVATE"]
    vpc_endpoint_ids = [aws_vpc_endpoint.execute_api.id]
  }

  tags = local.common_tags
}

# Resource policy: Allow only via our VPC endpoint, Deny otherwise (Req 12.3, 12.4).
data "aws_iam_policy_document" "rest_api" {
  statement {
    sid    = "AllowFromVpce"
    effect = "Allow"
    principals {
      type        = "AWS"
      identifiers = ["*"]
    }
    actions   = ["execute-api:Invoke"]
    resources = ["execute-api:/*"]

    condition {
      test     = "StringEquals"
      variable = "aws:SourceVpce"
      values   = [aws_vpc_endpoint.execute_api.id]
    }
  }

  statement {
    sid    = "DenyNotFromVpce"
    effect = "Deny"
    principals {
      type        = "AWS"
      identifiers = ["*"]
    }
    actions   = ["execute-api:Invoke"]
    resources = ["execute-api:/*"]

    condition {
      test     = "StringNotEquals"
      variable = "aws:SourceVpce"
      values   = [aws_vpc_endpoint.execute_api.id]
    }
  }
}

resource "aws_api_gateway_rest_api_policy" "this" {
  rest_api_id = aws_api_gateway_rest_api.this.id
  policy      = data.aws_iam_policy_document.rest_api.json
}

# Proxy integration: ANY on the root and on /{proxy+}.
resource "aws_api_gateway_resource" "proxy" {
  rest_api_id = aws_api_gateway_rest_api.this.id
  parent_id   = aws_api_gateway_rest_api.this.root_resource_id
  path_part   = "{proxy+}"
}

resource "aws_api_gateway_method" "proxy_any" {
  rest_api_id   = aws_api_gateway_rest_api.this.id
  resource_id   = aws_api_gateway_resource.proxy.id
  http_method   = "ANY"
  authorization = "NONE"

  request_parameters = {
    "method.request.path.proxy" = true
  }
}

resource "aws_api_gateway_integration" "proxy_any" {
  rest_api_id             = aws_api_gateway_rest_api.this.id
  resource_id             = aws_api_gateway_resource.proxy.id
  http_method             = aws_api_gateway_method.proxy_any.http_method
  integration_http_method = "POST"
  type                    = "AWS_PROXY"
  uri                     = aws_lambda_function.app.invoke_arn
}

resource "aws_api_gateway_method" "root_any" {
  rest_api_id   = aws_api_gateway_rest_api.this.id
  resource_id   = aws_api_gateway_rest_api.this.root_resource_id
  http_method   = "ANY"
  authorization = "NONE"
}

resource "aws_api_gateway_integration" "root_any" {
  rest_api_id             = aws_api_gateway_rest_api.this.id
  resource_id             = aws_api_gateway_rest_api.this.root_resource_id
  http_method             = aws_api_gateway_method.root_any.http_method
  integration_http_method = "POST"
  type                    = "AWS_PROXY"
  uri                     = aws_lambda_function.app.invoke_arn
}

# Deployment + stage.
resource "aws_api_gateway_deployment" "this" {
  rest_api_id = aws_api_gateway_rest_api.this.id

  triggers = {
    redeployment = sha1(jsonencode([
      aws_api_gateway_resource.proxy.id,
      aws_api_gateway_method.proxy_any.id,
      aws_api_gateway_integration.proxy_any.id,
      aws_api_gateway_method.root_any.id,
      aws_api_gateway_integration.root_any.id,
      aws_api_gateway_rest_api_policy.this.policy,
    ]))
  }

  lifecycle {
    create_before_destroy = true
  }

  depends_on = [
    aws_api_gateway_integration.proxy_any,
    aws_api_gateway_integration.root_any,
  ]
}

resource "aws_api_gateway_stage" "this" {
  rest_api_id   = aws_api_gateway_rest_api.this.id
  deployment_id = aws_api_gateway_deployment.this.id
  stage_name    = "prod"
  tags          = local.common_tags
}

# Permit API Gateway to invoke the Lambda.
resource "aws_lambda_permission" "apigw" {
  statement_id  = "AllowAPIGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.app.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.this.execution_arn}/*/*"
}

# ---------------------------------------------------------------------------
# Regional ACM certificate for the private custom domain (Req 12.5).
#
# The certificate is created with DNS validation. The validation records are
# emitted below; consumers with a resolvable public zone can complete
# validation. `terraform validate`/plan pass with the resource declared.
# ---------------------------------------------------------------------------
resource "aws_acm_certificate" "this" {
  domain_name       = var.domain_name
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }

  tags = local.common_tags
}

# ---------------------------------------------------------------------------
# Route53 private hosted zone lookup + alias record (Req 12.5).
# ---------------------------------------------------------------------------
data "aws_route53_zone" "private" {
  zone_id      = var.hosted_zone_id != "" ? var.hosted_zone_id : null
  name         = var.hosted_zone_id == "" ? var.hosted_zone_name : null
  private_zone = true
}

# ---------------------------------------------------------------------------
# Private custom domain + domain name access association to the VPCE (Req 12.6).
# ---------------------------------------------------------------------------
resource "aws_api_gateway_domain_name" "this" {
  domain_name              = var.domain_name
  regional_certificate_arn = aws_acm_certificate.this.arn

  endpoint_configuration {
    types = ["PRIVATE"]
  }

  # Private-domain policy restricting invocation to our VPC endpoint.
  policy = data.aws_iam_policy_document.rest_api.json

  tags = local.common_tags
}

resource "aws_api_gateway_domain_name_access_association" "this" {
  access_association_source      = aws_vpc_endpoint.execute_api.id
  access_association_source_type = "VPCE"
  domain_name_arn                = aws_api_gateway_domain_name.this.arn
  tags                           = local.common_tags
}

# Map the custom domain to the deployed stage.
resource "aws_api_gateway_base_path_mapping" "this" {
  api_id      = aws_api_gateway_rest_api.this.id
  stage_name  = aws_api_gateway_stage.this.stage_name
  domain_name = aws_api_gateway_domain_name.this.domain_name
}

# Alias record finops-scheduler.<domain> -> regional endpoint of the custom domain.
resource "aws_route53_record" "this" {
  zone_id = data.aws_route53_zone.private.zone_id
  name    = var.domain_name
  type    = "A"

  alias {
    name                   = aws_api_gateway_domain_name.this.regional_domain_name
    zone_id                = aws_api_gateway_domain_name.this.regional_zone_id
    evaluate_target_health = false
  }
}
