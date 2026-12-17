#!/usr/bin/env bash
# Delete the GitHub OIDC bootstrap stack. GitHub can no longer deploy after this.
# The OIDC provider goes too only if this stack created it (CreateOidcProvider=true).
set -euo pipefail
STACK=${STACK:-gazeek-dev-role-switcher-github-oidc}
REGION=${AWS_REGION:-eu-west-2}
aws cloudformation delete-stack --region "$REGION" --stack-name "$STACK"
aws cloudformation wait stack-delete-complete --region "$REGION" --stack-name "$STACK"
echo "deleted $STACK"
