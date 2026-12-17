#!/usr/bin/env bash
# Point `npm run dev` (http://localhost:5187) at the deployed Cognito and API: writes web/.env.local (gitignored).
set -euo pipefail
tool=$(cd "$(dirname "$0")/.." && pwd)
o() { terraform -chdir="$tool/infra/portal" output -raw "$1"; }
cat >"$tool/web/.env.local" <<ENV
VITE_REGION=$(grep -E '^\s*region' "$tool/infra/portal/terraform.tfvars" | sed -E 's/.*"(.*)".*/\1/')
VITE_COGNITO_DOMAIN=$(o cognito_domain)
VITE_CLIENT_ID=$(o client_id)
VITE_API_URL=$(o api_url)
VITE_REDIRECT_URI=http://localhost:5187/
ENV
echo "wrote web/.env.local"
