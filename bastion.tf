###############################################################################
# Optional SSM-based bastion (Req 13). Created only when enable_bastion_access
# is true (Req 13.1, 13.4). Provides operator access to the private UI without
# VPN/Direct Connect.
#
# Access pattern (no inbound ports, no public IP): connect via SSM Session
# Manager port forwarding, e.g.
#
#   aws ssm start-session \
#     --target <bastion_instance_id> \
#     --document-name AWS-StartPortForwardingSessionToRemoteHost \
#     --parameters host="<execute-api-endpoint-dns>",portNumber="443",localPortNumber="8443"
#
# then browse https://localhost:8443 (the friendly finops-scheduler.<domain>
# name does not resolve over this path; use localhost or an /etc/hosts entry).
###############################################################################

# Amazon Linux 2023 arm64 AMI (Req 13.2).
data "aws_ami" "al2023_arm64" {
  count       = var.enable_bastion_access ? 1 : 0
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-arm64"]
  }

  filter {
    name   = "architecture"
    values = ["arm64"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

# Instance profile granting SSM Session Manager access (Req 13.3).
data "aws_iam_policy_document" "bastion_assume_role" {
  count = var.enable_bastion_access ? 1 : 0

  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "bastion" {
  count              = var.enable_bastion_access ? 1 : 0
  name               = "${local.name_prefix}-bastion"
  assume_role_policy = data.aws_iam_policy_document.bastion_assume_role[0].json
  tags               = local.common_tags
}

resource "aws_iam_role_policy_attachment" "bastion_ssm" {
  count      = var.enable_bastion_access ? 1 : 0
  role       = aws_iam_role.bastion[0].name
  policy_arn = "arn:${local.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "bastion" {
  count = var.enable_bastion_access ? 1 : 0
  name  = "${local.name_prefix}-bastion"
  role  = aws_iam_role.bastion[0].name
  tags  = local.common_tags
}

# Security group: egress 443 to the VPC endpoint only.
resource "aws_security_group" "bastion" {
  count       = var.enable_bastion_access ? 1 : 0
  name        = "${local.name_prefix}-bastion"
  description = "Bastion egress to the execute-api VPC endpoint over HTTPS."
  vpc_id      = var.vpc_id
  tags        = merge(local.common_tags, { "Name" = "${local.name_prefix}-bastion" })
}

resource "aws_vpc_security_group_egress_rule" "bastion_https_to_vpce" {
  count                        = var.enable_bastion_access ? 1 : 0
  security_group_id            = aws_security_group.bastion[0].id
  description                  = "HTTPS to the execute-api endpoint"
  referenced_security_group_id = aws_security_group.vpce.id
  from_port                    = 443
  to_port                      = 443
  ip_protocol                  = "tcp"
}

# t4g.nano bastion in the first private subnet, no public IP (Req 13.2).
resource "aws_instance" "bastion" {
  count                       = var.enable_bastion_access ? 1 : 0
  ami                         = data.aws_ami.al2023_arm64[0].id
  instance_type               = "t4g.nano"
  subnet_id                   = var.subnet_ids[0]
  associate_public_ip_address = false
  iam_instance_profile        = aws_iam_instance_profile.bastion[0].name
  vpc_security_group_ids      = [aws_security_group.bastion[0].id]

  metadata_options {
    http_tokens   = "required"
    http_endpoint = "enabled"
  }

  root_block_device {
    encrypted = true
  }

  tags = merge(local.common_tags, { "Name" = "${local.name_prefix}-bastion" })
}
