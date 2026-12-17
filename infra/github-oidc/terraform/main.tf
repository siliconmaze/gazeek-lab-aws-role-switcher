# Let GitHub Actions deploy the portal with no AWS keys stored anywhere.
#
# GitHub gives each workflow job a short-lived OpenID Connect (OIDC) token. AWS STS swaps it for role credentials
# (sts:AssumeRoleWithWebIdentity) only if the token's claims match the trust policy below:
#   aud = sts.amazonaws.com
#   sub = repo:<owner>/<repo>:environment:dev       -> the deploy role (a job in the "dev" environment)
#   sub = repo:<owner>/<repo>:pull_request          -> the plan role (read-only)
# Exact strings, no wildcards: another repo, another branch or another environment gets nothing.
#
# Apply this root by hand, once, as an admin. It is the one thing the deploy role cannot create for itself.
# The same resources as ../cloudformation/template.yaml: pick one.

variable "github_owner" {
  type    = string
  default = "siliconmaze"
}

variable "github_repo" {
  type    = string
  default = "gazeek-lab-aws-role-switcher"
}

variable "github_subject_prefix" {
  description = <<-EOT
    The start of the repo's OIDC subject, exactly as GitHub reports it:
      gh api repos/OWNER/REPO/actions/oidc/customization/sub --jq .sub_claim_prefix
    A repo created after 15 Jul 2026 uses the immutable form repo:OWNER@OWNER-ID/REPO@REPO-ID, which a name-only
    trust policy never matches. Empty means the older name-only form repo:OWNER/REPO.
  EOT
  type        = string
  default     = ""
}

variable "github_environment" {
  description = "The GitHub environment whose jobs may deploy. Give it required reviewers in the repo's settings."
  type        = string
  default     = "dev"
}

variable "create_oidc_provider" {
  description = "An account has one provider per URL. Set false if token.actions.githubusercontent.com is already there (aws iam list-open-id-connect-providers)."
  type        = bool
  default     = true
}

variable "state_bucket" {
  description = "The S3 bucket that holds Terraform state (as in backend.hcl)."
  type        = string
}

variable "state_key_prefix" {
  type    = string
  default = "tfstate/role-switcher/"
}

locals {
  oidc_url     = "token.actions.githubusercontent.com"
  repo         = "${var.github_owner}/${var.github_repo}"
  sub_prefix   = var.github_subject_prefix != "" ? var.github_subject_prefix : "repo:${local.repo}"
  boundary_arn = "arn:${local.arn}:iam::${local.account}:policy/${var.prefix}-boundary"
  ci_roles     = "arn:${local.arn}:iam::${local.account}:role/${var.prefix}-gha-*"
  state_arn    = "arn:${local.arn}:s3:::${var.state_bucket}"
}

# No thumbprint: for GitHub's provider IAM checks the certificate against its own trusted root CAs.
resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_oidc_provider ? 1 : 0
  url            = "https://${local.oidc_url}"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_openid_connect_provider" "github" {
  count = var.create_oidc_provider ? 0 : 1
  url   = "https://${local.oidc_url}"
}

locals {
  oidc_provider_arn = var.create_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : data.aws_iam_openid_connect_provider.github[0].arn
}

data "aws_iam_policy_document" "trust" {
  for_each = {
    deploy = "${local.sub_prefix}:environment:${var.github_environment}"
    plan   = "${local.sub_prefix}:pull_request"
  }
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.oidc_provider_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_url}:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_url}:sub"
      values   = [each.value]
    }
  }
}

resource "aws_iam_role" "deploy" {
  name                 = "${var.prefix}-gha-deploy"
  description          = "GitHub Actions: deploys the role switcher portal from ${local.repo}, environment ${var.github_environment} only."
  assume_role_policy   = data.aws_iam_policy_document.trust["deploy"].json
  max_session_duration = 3600
  permissions_boundary = aws_iam_policy.boundary.arn
}

resource "aws_iam_role_policy" "deploy" {
  name   = "deploy-role-switcher"
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.deploy.json
}

resource "aws_iam_role" "plan" {
  name                 = "${var.prefix}-gha-plan"
  description          = "GitHub Actions: terraform plan for pull requests in ${local.repo}. Read-only."
  assume_role_policy   = data.aws_iam_policy_document.trust["plan"].json
  max_session_duration = 3600
  permissions_boundary = aws_iam_policy.boundary.arn
}

resource "aws_iam_role_policy" "plan" {
  name   = "plan-role-switcher"
  role   = aws_iam_role.plan.id
  policy = data.aws_iam_policy_document.plan.json
}

output "oidc_provider_arn" {
  value = local.oidc_provider_arn
}

output "deploy_role_arn" {
  value = aws_iam_role.deploy.arn
}

output "plan_role_arn" {
  value = aws_iam_role.plan.arn
}

output "permissions_boundary_arn" {
  value = aws_iam_policy.boundary.arn
}
