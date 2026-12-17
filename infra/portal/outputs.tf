output "site_url" {
  description = "The portal."
  value       = local.site_url
}

output "api_url" {
  value = trimsuffix(aws_apigatewayv2_stage.default.invoke_url, "/")
}

output "cognito_domain" {
  value = local.cognito_domain
}

output "user_pool_id" {
  value = aws_cognito_user_pool.pool.id
}

output "client_id" {
  value = aws_cognito_user_pool_client.web.id
}

output "site_bucket" {
  value = aws_s3_bucket.site.id
}

output "distribution_id" {
  value = aws_cloudfront_distribution.site.id
}

output "api_role_arn" {
  value = aws_iam_role.api.arn
}
