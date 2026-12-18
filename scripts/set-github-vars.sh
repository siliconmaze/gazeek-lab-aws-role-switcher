#!/usr/bin/env bash
# Copy your local settings into the GitHub repo (gh variable set / gh secret set). None of them is a credential: the
# workflows log in to AWS with OIDC. The values that contain your account number (role ARNs, state bucket) are stored
# as secrets anyway, because a public repo's Actions logs are public and GitHub masks secrets in them.
#   gh auth login; scripts/set-github-vars.sh [owner/repo]
set -euo pipefail
tool=$(cd "$(dirname "$0")/.." && pwd)
repo=${1:-siliconmaze/gazeek-lab-aws-role-switcher}
tfvar() { grep -E "^[[:space:]]*$2[[:space:]]*=" "$tool/infra/$1/terraform.tfvars" | head -1 | sed -E 's/[^=]*=[[:space:]]*"?([^"]*)"?.*/\1/'; }
hcl() { grep -E "^[[:space:]]*$1[[:space:]]*=" "$tool/infra/portal/backend.hcl" | head -1 | sed -E 's/[^=]*=[[:space:]]*"?([^"]*)"?.*/\1/'; }
oidc() { terraform -chdir="$tool/infra/github-oidc/terraform" output -raw "$1"; }

set_var() { echo "  variable $1"; gh variable set "$1" --repo "$repo" --body "$2"; }
set_masked() { echo "  secret   $1"; gh secret set "$1" --repo "$repo" --body "$2"; }
echo "Setting Actions variables on $repo:"
set_var AWS_REGION "$(tfvar portal region)"
set_var DEPLOY_ENABLED true   # turns on the deploy job in .github/workflows/deploy.yml
set_masked TF_STATE_BUCKET "$(hcl bucket)"
set_masked AWS_DEPLOY_ROLE_ARN "$(oidc deploy_role_arn)"
set_masked AWS_PLAN_ROLE_ARN "$(oidc plan_role_arn)"
set_masked PERMISSIONS_BOUNDARY_ARN "$(oidc permissions_boundary_arn)"
# The dev environment: deploy only from main (the OIDC sub names the environment, not a branch).
gh api -X PUT "repos/$repo/environments/dev" --input - >/dev/null <<'JSON'
{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
JSON
gh api -X POST "repos/$repo/environments/dev/deployment-branch-policies" -f name=main -f type=branch >/dev/null 2>&1 || true
echo "Done. Environment 'dev' deploys from main only."
echo "Now add yourself as a required reviewer: Settings > Environments > dev > Required reviewers."
