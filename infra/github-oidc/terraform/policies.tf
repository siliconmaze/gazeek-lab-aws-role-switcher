# What the CI roles may do.
#
# deploy: only resources named <prefix>-*, in this Region, plus its own Terraform state. It may create roles only
#         if they carry the boundary below, so it can never make a role stronger than itself.
# plan:   read the same things, read the state; write nothing.
# boundary: the ceiling for every role here and every role the deploy role creates. Even a mistake in a policy
#           cannot give more than this.

locals {
  region  = var.region
  own     = "${var.prefix}-*"
  roles   = "arn:${local.arn}:iam::${local.account}:role/${var.prefix}-*"
  fns     = "arn:${local.arn}:lambda:${local.region}:${local.account}:function:${var.prefix}-*"
  logs    = ["arn:${local.arn}:logs:${local.region}:${local.account}:log-group:/aws/lambda/${var.prefix}-*", "arn:${local.arn}:logs:${local.region}:${local.account}:log-group:/aws/apigateway/${var.prefix}-*"]
  buckets = ["arn:${local.arn}:s3:::${var.prefix}-*", "arn:${local.arn}:s3:::${var.prefix}-*/*"]
  apis    = ["arn:${local.arn}:apigateway:${local.region}::/apis", "arn:${local.arn}:apigateway:${local.region}::/apis/*", "arn:${local.arn}:apigateway:${local.region}::/tags/*"]
  pools   = "arn:${local.arn}:cognito-idp:${local.region}:${local.account}:userpool/*"
}

# ------------------------------------------------------------------ the boundary

data "aws_iam_policy_document" "boundary" {
  statement {
    sid    = "CeilingServices"
    effect = "Allow"
    actions = [
      "s3:*", "iam:*", "lambda:*", "logs:*", "apigateway:*", "cognito-idp:*", "cloudfront:*", "sts:*",
    ]
    resources = ["*"]
  }
  statement {
    sid         = "ThisRegionOnly"
    effect      = "Deny"
    not_actions = ["iam:*", "sts:*", "cloudfront:*", "s3:ListAllMyBuckets"]
    resources   = ["*"]
    condition {
      test     = "StringNotEquals"
      variable = "aws:RequestedRegion"
      values   = [local.region]
    }
  }
  statement {
    sid       = "NoLongTermKeysOrUsers"
    effect    = "Deny"
    actions   = ["iam:CreateUser", "iam:CreateAccessKey", "iam:CreateLoginProfile", "iam:UpdateLoginProfile", "iam:CreateServiceSpecificCredential"]
    resources = ["*"]
  }
  statement {
    sid       = "NewRolesCarryThisBoundary"
    effect    = "Deny"
    actions   = ["iam:CreateRole", "iam:PutRolePermissionsBoundary"]
    resources = ["*"]
    condition {
      test     = "StringNotEquals"
      variable = "iam:PermissionsBoundary"
      values   = [local.boundary_arn]
    }
  }
  statement {
    sid       = "BoundaryStays"
    effect    = "Deny"
    actions   = ["iam:DeleteRolePermissionsBoundary"]
    resources = ["*"]
  }
  statement {
    sid    = "CannotChangeCiRolesOrThisBoundary"
    effect = "Deny"
    actions = [
      "iam:UpdateAssumeRolePolicy", "iam:PutRolePolicy", "iam:DeleteRolePolicy", "iam:AttachRolePolicy",
      "iam:DetachRolePolicy", "iam:DeleteRole", "iam:UpdateRole", "iam:TagRole", "iam:UntagRole",
      "iam:CreatePolicyVersion", "iam:DeletePolicyVersion", "iam:SetDefaultPolicyVersion", "iam:DeletePolicy",
    ]
    resources = [local.ci_roles, local.boundary_arn]
  }
}

resource "aws_iam_policy" "boundary" {
  name        = "${var.prefix}-boundary"
  description = "Ceiling for the role switcher's CI roles and every role they create."
  policy      = data.aws_iam_policy_document.boundary.json
}

# ------------------------------------------------------------------ deploy

data "aws_iam_policy_document" "deploy" {
  statement {
    sid       = "StateList"
    actions   = ["s3:ListBucket"]
    resources = [local.state_arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["${var.state_key_prefix}*"]
    }
  }
  statement {
    sid       = "StateReadWriteAndLock"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${local.state_arn}/${var.state_key_prefix}*"]
  }
  statement {
    sid       = "SiteBuckets"
    actions   = ["s3:*"]
    resources = local.buckets
  }
  statement {
    sid       = "CreateRolesOnlyWithBoundary"
    actions   = ["iam:CreateRole", "iam:PutRolePermissionsBoundary"]
    resources = [local.roles]
    condition {
      test     = "StringEquals"
      variable = "iam:PermissionsBoundary"
      values   = [local.boundary_arn]
    }
  }
  statement {
    sid = "ManageOwnRoles"
    actions = [
      "iam:GetRole", "iam:DeleteRole", "iam:UpdateRole", "iam:UpdateRoleDescription", "iam:UpdateAssumeRolePolicy",
      "iam:TagRole", "iam:UntagRole", "iam:ListRoleTags", "iam:GetRolePolicy", "iam:PutRolePolicy",
      "iam:DeleteRolePolicy", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies", "iam:ListInstanceProfilesForRole",
    ]
    resources = [local.roles]
  }
  statement {
    sid       = "PassOnlyTheApiRoleToLambda"
    actions   = ["iam:PassRole"]
    resources = ["arn:${local.arn}:iam::${local.account}:role/${var.prefix}-api"]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["lambda.amazonaws.com"]
    }
  }
  statement {
    sid       = "ReadOidcProvider"
    actions   = ["iam:GetOpenIDConnectProvider", "iam:GetPolicy", "iam:GetPolicyVersion"]
    resources = ["arn:${local.arn}:iam::${local.account}:oidc-provider/${local.oidc_url}", local.boundary_arn]
  }
  statement {
    sid       = "OwnFunctions"
    actions   = ["lambda:*"]
    resources = [local.fns]
  }
  statement {
    sid       = "OwnLogGroups"
    actions   = ["logs:*"]
    resources = concat(local.logs, [for l in local.logs : "${l}:*"])
  }
  statement {
    sid = "LogsAccountLevel" # these actions have no resource-level permissions
    actions = [
      "logs:DescribeLogGroups", "logs:CreateLogDelivery", "logs:GetLogDelivery", "logs:UpdateLogDelivery",
      "logs:DeleteLogDelivery", "logs:ListLogDeliveries", "logs:PutResourcePolicy", "logs:DescribeResourcePolicies",
    ]
    resources = ["*"]
  }
  statement {
    sid       = "HttpApisInThisRegion" # API Gateway ARNs carry ids, not names: scoped to this Region's HTTP APIs
    actions   = ["apigateway:GET", "apigateway:POST", "apigateway:PUT", "apigateway:PATCH", "apigateway:DELETE"]
    resources = local.apis
  }
  statement {
    sid       = "UserPoolsInThisRegion" # Cognito ARNs carry ids, not names
    actions   = ["cognito-idp:*"]
    resources = [local.pools]
  }
  statement {
    sid       = "CognitoAccountLevel"
    actions   = ["cognito-idp:CreateUserPool", "cognito-idp:DescribeUserPoolDomain", "cognito-idp:ListUserPools", "cognito-idp:TagResource"]
    resources = ["*"]
  }
  statement {
    sid = "CloudFront" # distributions are tagged by the provider's default_tags; changes only to ours
    actions = [
      "cloudfront:UpdateDistribution", "cloudfront:DeleteDistribution", "cloudfront:CreateInvalidation",
      "cloudfront:UntagResource",
    ]
    resources = ["arn:${local.arn}:cloudfront::${local.account}:distribution/*"]
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Project"
      values   = [var.tags["Project"]]
    }
  }
  statement {
    sid = "CloudFrontCreateAndRead"
    actions = [
      "cloudfront:CreateDistribution", "cloudfront:TagResource", "cloudfront:Get*", "cloudfront:List*",
      "cloudfront:CreateOriginAccessControl", "cloudfront:UpdateOriginAccessControl", "cloudfront:DeleteOriginAccessControl",
      "cloudfront:CreateResponseHeadersPolicy", "cloudfront:UpdateResponseHeadersPolicy", "cloudfront:DeleteResponseHeadersPolicy",
    ]
    resources = ["*"]
  }
}

# ------------------------------------------------------------------ plan (read-only)

data "aws_iam_policy_document" "plan" {
  statement {
    sid       = "StateList"
    actions   = ["s3:ListBucket"]
    resources = [local.state_arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["${var.state_key_prefix}*"]
    }
  }
  statement {
    sid       = "StateRead"
    actions   = ["s3:GetObject"]
    resources = ["${local.state_arn}/${var.state_key_prefix}*"]
  }
  statement {
    sid       = "ReadOwnResources"
    actions   = ["s3:Get*", "s3:List*", "iam:Get*", "iam:List*", "lambda:Get*", "lambda:List*", "logs:Describe*", "logs:List*"]
    resources = concat(local.buckets, [local.roles, local.fns, local.boundary_arn, "arn:${local.arn}:iam::${local.account}:oidc-provider/${local.oidc_url}"], local.logs)
  }
  statement {
    sid       = "ReadIdBasedResources"
    actions   = ["apigateway:GET", "cognito-idp:Describe*", "cognito-idp:Get*", "cognito-idp:List*", "cloudfront:Get*", "cloudfront:List*", "logs:DescribeLogGroups"]
    resources = ["*"]
  }
}
