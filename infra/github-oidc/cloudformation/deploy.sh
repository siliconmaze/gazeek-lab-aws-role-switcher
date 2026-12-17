#!/usr/bin/env bash
# Create or update the GitHub OIDC bootstrap stack. Run once, as an admin, from your own machine.
#   cp parameters.example.json parameters.json   # edit: your bucket, owner, repo; CreateOidcProvider false if you have one
#   ./deploy.sh
# The same resources as ../terraform. CAPABILITY_NAMED_IAM: the stack makes IAM roles and a policy with fixed names.
set -euo pipefail
cd "$(dirname "$0")"
STACK=${STACK:-gazeek-dev-role-switcher-github-oidc}
REGION=${AWS_REGION:-eu-west-2}
[ -f parameters.json ] || { echo "parameters.json missing: copy parameters.example.json and edit it" >&2; exit 1; }

overrides=$(python3 -c 'import json;print(" ".join(f"{p[\"ParameterKey\"]}={p[\"ParameterValue\"]}" for p in json.load(open("parameters.json"))))')
# shellcheck disable=SC2086
aws cloudformation deploy \
  --region "$REGION" \
  --stack-name "$STACK" \
  --template-file template.yaml \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides $overrides \
  --tags Project=gazeek Environment=dev Provisioner=gazeek \
  --no-fail-on-empty-changeset

aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output table
