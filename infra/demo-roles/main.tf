# Two demo roles to switch into, for part 3's local tool and part 4's portal alike.
# They can do almost nothing: the lesson is the switching, not the permissions.
#
# Trust: the account, narrowed with aws:PrincipalArn to exact ARNs (the portal's Lambda role, plus any you add for
# the local tool). Trusting by ARN in a condition, not as the Principal, means this root can be applied before the
# Lambda role exists. No wildcards.

variable "api_role_name" {
  description = "The portal Lambda function's execution role (created by infra/portal)."
  type        = string
  default     = "gazeek-dev-role-switcher-api"
}

variable "extra_trusted_principal_arns" {
  description = "Other exact role or user ARNs allowed to assume the demo roles, for example your IAM Identity Center role for the part 3 tool."
  type        = list(string)
  default     = []
}

locals {
  trusted = concat(["arn:${local.arn}:iam::${local.account}:role/${var.api_role_name}"], var.extra_trusted_principal_arns)
}

data "aws_iam_policy_document" "trust" {
  statement {
    sid     = "OnlyTheseCallers"
    actions = ["sts:AssumeRole", "sts:SetSourceIdentity", "sts:TagSession"]
    principals {
      type        = "AWS"
      identifiers = ["arn:${local.arn}:iam::${local.account}:root"]
    }
    condition {
      test     = "ArnEquals"
      variable = "aws:PrincipalArn"
      values   = local.trusted
    }
  }
}

resource "aws_iam_role" "readonly" {
  name                 = "${var.prefix}-demo-readonly"
  description          = "Demo role for the AWS role switcher: no permissions at all (sts:GetCallerIdentity needs none)."
  assume_role_policy   = data.aws_iam_policy_document.trust.json
  max_session_duration = 3600
  permissions_boundary = var.permissions_boundary_arn
}

resource "aws_iam_role" "dev" {
  name                 = "${var.prefix}-demo-dev"
  description          = "Demo role for the AWS role switcher: may list S3 bucket names, nothing more."
  assume_role_policy   = data.aws_iam_policy_document.trust.json
  max_session_duration = 3600
  permissions_boundary = var.permissions_boundary_arn
}

data "aws_iam_policy_document" "dev" {
  statement {
    sid       = "ListBucketNamesOnly"
    actions   = ["s3:ListAllMyBuckets"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "dev" {
  name   = "list-bucket-names"
  role   = aws_iam_role.dev.id
  policy = data.aws_iam_policy_document.dev.json
}

output "readonly_role_arn" {
  value = aws_iam_role.readonly.arn
}

output "dev_role_arn" {
  value = aws_iam_role.dev.arn
}
