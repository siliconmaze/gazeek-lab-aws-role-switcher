terraform {
  # 1.10 or later: the S3 backend locks with a lock file in the bucket itself (use_lockfile), no DynamoDB table.
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }

  # Partial configuration: the bucket, key and Region come from backend.hcl (gitignored), so no account-specific
  # name is in this public repo. terraform init -backend-config=backend.hcl
  backend "s3" {}
}

provider "aws" {
  region = var.region

  default_tags {
    tags = var.tags
  }
}
