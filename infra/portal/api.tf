# The API: an HTTP API with a JWT authorizer in front of one Python Lambda function.
# API Gateway checks the Cognito access token (issuer, expiry, client_id) before the function ever runs.

variable "demo_role_names" {
  description = "Roles the function may assume (infra/demo-roles). Exact names: no wildcards."
  type        = list(string)
  default     = ["gazeek-dev-role-switcher-demo-readonly", "gazeek-dev-role-switcher-demo-dev"]
}

variable "log_retention_days" {
  type    = number
  default = 30
}

locals {
  fn_name        = "${var.prefix}-api"
  demo_role_arns = [for n in var.demo_role_names : "arn:${local.arn}:iam::${local.account}:role/${n}"]
  tool_root      = "${path.module}/../.."
  core_files     = setunion(["__init__.py"], fileset("${local.tool_root}/src/awsr", "core/*.py"))
}

# The package: api/handler.py and roles.json, plus the part 3 tool's core (src/awsr/core), unchanged.
data "archive_file" "api" {
  type        = "zip"
  output_path = "${path.module}/.terraform/api.zip"

  source {
    content  = file("${local.tool_root}/api/handler.py")
    filename = "handler.py"
  }
  source {
    content  = file("${local.tool_root}/api/roles.json")
    filename = "roles.json"
  }
  dynamic "source" {
    for_each = local.core_files
    content {
      content  = file("${local.tool_root}/src/awsr/${source.value}")
      filename = "awsr/${source.value}"
    }
  }
}

data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account]
    }
  }
}

resource "aws_iam_role" "api" {
  name                 = local.fn_name # demo-roles trusts exactly this ARN
  assume_role_policy   = data.aws_iam_policy_document.lambda_trust.json
  permissions_boundary = var.permissions_boundary_arn
}

data "aws_iam_policy_document" "api" {
  statement {
    sid       = "AssumeOnlyTheDemoRoles"
    actions   = ["sts:AssumeRole", "sts:SetSourceIdentity", "sts:TagSession"]
    resources = local.demo_role_arns
  }
  statement {
    sid       = "OwnLogsOnly"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.fn.arn}:*"]
  }
}

resource "aws_iam_role_policy" "api" {
  name   = "assume-demo-roles"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

resource "aws_cloudwatch_log_group" "fn" {
  name              = "/aws/lambda/${local.fn_name}"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "api" {
  function_name    = local.fn_name
  role             = aws_iam_role.api.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "handler.handler"
  filename         = data.archive_file.api.output_path
  source_code_hash = data.archive_file.api.output_base64sha256
  memory_size      = 256
  timeout          = 10

  # Configuration, not secrets: there are none. A team with real secrets would use SSM SecureString or Secrets Manager.
  environment {
    variables = {
      ACCOUNT_ID              = local.account
      DEFAULT_SESSION_SECONDS = "900"
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.fn.name
  }
}

resource "aws_apigatewayv2_api" "api" {
  name          = "${var.prefix}-api"
  protocol_type = "HTTP"

  # Browsers may call it from the portal and the local dev server only. API Gateway answers the preflights itself.
  cors_configuration {
    allow_origins = [trimsuffix(local.site_url, "/"), trimsuffix(local.local_url, "/")]
    allow_methods = ["GET", "POST"]
    allow_headers = ["authorization", "content-type"]
    max_age       = 600
  }
}

resource "aws_apigatewayv2_authorizer" "cognito" {
  api_id           = aws_apigatewayv2_api.api.id
  name             = "cognito"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]
  jwt_configuration {
    issuer   = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.pool.id}"
    audience = [aws_cognito_user_pool_client.web.id] # matched against the access token's client_id
  }
}

resource "aws_apigatewayv2_integration" "fn" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "r" {
  for_each           = toset(["GET /me", "GET /roles", "POST /assume", "POST /console"])
  api_id             = aws_apigatewayv2_api.api.id
  route_key          = each.key
  target             = "integrations/${aws_apigatewayv2_integration.fn.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/apigateway/${var.prefix}-api"
  retention_in_days = var.log_retention_days
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_burst_limit = 20
    throttling_rate_limit  = 10
  }

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api.arn
    format = jsonencode({
      requestId = "$context.requestId"
      time      = "$context.requestTime"
      route     = "$context.routeKey"
      status    = "$context.status"
      user      = "$context.authorizer.claims.username"
      ip        = "$context.identity.sourceIp"
      error     = "$context.authorizer.error"
    })
  }
}

resource "aws_lambda_permission" "apigw" {
  statement_id  = "AllowHttpApi"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}
