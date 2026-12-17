# Sign-in: an Amazon Cognito user pool with managed login. Nobody can sign themselves up; an admin adds people and
# puts them in a group. The group decides which roles they see (api/roles.json).

variable "local_port" {
  description = "The Vite dev server's port, allowed as a local callback (http://localhost is the one plain-HTTP callback Cognito accepts)."
  type        = number
  default     = 5187
}

variable "groups" {
  description = "Cognito groups. api/roles.json maps each role to the groups that may assume it."
  type        = map(string)
  default = {
    readonly   = "May assume the read-only demo role."
    developers = "May assume both demo roles."
  }
}

locals {
  site_url       = "https://${aws_cloudfront_distribution.site.domain_name}/"
  local_url      = "http://localhost:${var.local_port}/"
  domain_prefix  = "${var.prefix}-${local.account}"
  cognito_domain = "https://${local.domain_prefix}.auth.${var.region}.amazoncognito.com"
}

resource "aws_cognito_user_pool" "pool" {
  name                = "${var.prefix}-users"
  user_pool_tier      = "ESSENTIALS" # managed login needs Essentials or Plus; Lite has only the classic hosted UI
  deletion_protection = "INACTIVE"   # so teardown.sh can remove it; set ACTIVE for a real team

  username_configuration {
    case_sensitive = false
  }

  admin_create_user_config {
    allow_admin_create_user_only = true # no self sign-up
  }

  password_policy {
    minimum_length                   = 14
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = true
    temporary_password_validity_days = 3
  }

  mfa_configuration = "OPTIONAL"
  software_token_mfa_configuration {
    enabled = true
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "admin_only"
      priority = 1
    }
  }
}

resource "aws_cognito_user_group" "group" {
  for_each     = var.groups
  user_pool_id = aws_cognito_user_pool.pool.id
  name         = each.key
  description  = each.value
}

resource "aws_cognito_user_pool_domain" "domain" {
  domain                = local.domain_prefix
  user_pool_id          = aws_cognito_user_pool.pool.id
  managed_login_version = 2 # the newer managed login pages, not the classic hosted UI
}

# A public client: a single-page app cannot keep a secret, so it has none and uses PKCE instead.
resource "aws_cognito_user_pool_client" "web" {
  name            = "${var.prefix}-web"
  user_pool_id    = aws_cognito_user_pool.pool.id
  generate_secret = false

  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]
  supported_identity_providers         = ["COGNITO"]
  callback_urls                        = [local.site_url, local.local_url]
  logout_urls                          = [local.site_url, local.local_url]

  explicit_auth_flows           = ["ALLOW_REFRESH_TOKEN_AUTH"] # sign-in only through managed login
  prevent_user_existence_errors = "ENABLED"
  enable_token_revocation       = true

  access_token_validity  = 60
  id_token_validity      = 60
  refresh_token_validity = 8
  token_validity_units {
    access_token  = "minutes"
    id_token      = "minutes"
    refresh_token = "hours"
  }
}

# Managed login shows nothing until the app client has a style; this takes Cognito's own.
resource "aws_cognito_managed_login_branding" "web" {
  user_pool_id                = aws_cognito_user_pool.pool.id
  client_id                   = aws_cognito_user_pool_client.web.id
  use_cognito_provided_values = true
}
