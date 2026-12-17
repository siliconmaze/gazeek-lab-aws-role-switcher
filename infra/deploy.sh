#!/usr/bin/env bash
# First deploy, by hand, from your machine (GitHub Actions takes over after: .github/workflows/deploy.yml).
#   1. demo-roles: the roles to switch into
#   2. portal: Cognito, the API and Lambda, the bucket and CloudFront
#   3. build the page and copy it to the bucket, then clear CloudFront's cache
#   4. a test user in the developers group, its password in infra/.test-user.local (gitignored, yours only)
# Needs: terraform >= 1.10, AWS CLI v2, Node 22+, and AWS credentials for the account (AWS_PROFILE or exported keys).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
tool=$(dirname "$here")
auto=${AUTO_APPROVE:+-auto-approve}

echo "== 1/4 demo roles"
"$here/demo-roles/apply.sh" $auto
echo "== 2/4 portal"
"$here/portal/apply.sh" $auto

out() { terraform -chdir="$here/portal" output -raw "$1"; }
bucket=$(out site_bucket); dist=$(out distribution_id); pool=$(out user_pool_id); site=$(out site_url)
region=$(grep -E '^\s*region' "$here/portal/terraform.tfvars" | sed -E 's/.*"(.*)".*/\1/' || true); region=${region:-eu-west-2}

echo "== 3/4 build and upload the page"
(cd "$tool/web" && npm ci --no-audit --no-fund && npm run build)
# Hashed assets can be cached for a year; index.html must always be fresh. config.json is Terraform's: left alone.
aws s3 sync "$tool/web/dist/assets" "s3://$bucket/assets" --delete --cache-control "public,max-age=31536000,immutable"
aws s3 cp "$tool/web/dist/index.html" "s3://$bucket/index.html" --cache-control "no-cache" --content-type "text/html"
aws cloudfront create-invalidation --distribution-id "$dist" --paths "/index.html" "/config.json" --query 'Invalidation.Id' --output text

echo "== 4/4 test user"
user=gazeek-role-switcher-test
secret_file="$here/.test-user.local"
if aws cognito-idp admin-get-user --region "$region" --user-pool-id "$pool" --username "$user" >/dev/null 2>&1; then
  echo "$user already exists (password in $secret_file)"
else
  # 20 random characters plus one of each kind the password policy asks for. Never printed, never in Terraform state.
  # (|| true: head stops reading early, so tr ends on a broken pipe, which pipefail would treat as a failure.)
  pw="$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom 2>/dev/null | head -c 20 || true)aZ9!"
  aws cognito-idp admin-create-user --region "$region" --user-pool-id "$pool" --username "$user" --message-action SUPPRESS >/dev/null
  aws cognito-idp admin-set-user-password --region "$region" --user-pool-id "$pool" --username "$user" --password "$pw" --permanent
  aws cognito-idp admin-add-user-to-group --region "$region" --user-pool-id "$pool" --username "$user" --group-name developers
  umask 077
  printf 'url=%s\nusername=%s\npassword=%s\n' "$site" "$user" "$pw" >"$secret_file"
  echo "created $user in the developers group; its password is in $secret_file"
fi

echo
echo "Portal: $site  (CloudFront can take a few minutes to reach every edge)"
