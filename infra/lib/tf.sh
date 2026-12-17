#!/usr/bin/env bash
# tf.sh <root-dir> <plan|apply|destroy|init> [terraform args...]
# Every root reads its own gitignored backend.hcl (where the state lives) and terraform.tfvars (your values).
set -euo pipefail
root=$1; action=$2; shift 2
cd "$root"
for f in backend.hcl terraform.tfvars; do
  [ -f "$f" ] || { echo "$root/$f is missing: copy $f.example and fill in your values" >&2; exit 1; }
done
terraform init -input=false -backend-config=backend.hcl >/dev/null
case "$action" in
  init) ;;
  plan) terraform plan -input=false "$@" ;;
  apply) terraform apply -input=false "$@" ;;
  destroy) terraform destroy -input=false "$@" ;;
  *) echo "unknown action $action" >&2; exit 2 ;;
esac
