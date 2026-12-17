#!/usr/bin/env bash
# Remove everything deploy.sh made: the portal (its bucket is emptied by force_destroy), then the demo roles.
# The GitHub OIDC bootstrap is separate: github-oidc/terraform/destroy.sh or github-oidc/cloudformation/delete.sh.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
auto=${AUTO_APPROVE:+-auto-approve}
"$here/portal/destroy.sh" $auto
"$here/demo-roles/destroy.sh" $auto
rm -f "$here/.test-user.local"
echo "Torn down. Terraform state files stay in the bucket (empty) until you delete them."
