variable "region" {
  description = "AWS Region for everything here."
  type        = string
  default     = "eu-west-2"
}

variable "prefix" {
  description = "Every resource name starts with this, so policies can be scoped to it."
  type        = string
  default     = "gazeek-dev-role-switcher"
}

variable "tags" {
  description = "Tags on every resource (provider default_tags)."
  type        = map(string)
  default = {
    Project     = "gazeek"
    Environment = "dev"
    Provisioner = "gazeek"
  }
}

variable "permissions_boundary_arn" {
  description = "Permissions boundary for every role this root creates. Set it once github-oidc is in place: the GitHub deploy role may only create roles that carry it."
  type        = string
  default     = null
}

data "aws_caller_identity" "me" {}
data "aws_partition" "current" {}

locals {
  account = data.aws_caller_identity.me.account_id
  arn     = data.aws_partition.current.partition
}
