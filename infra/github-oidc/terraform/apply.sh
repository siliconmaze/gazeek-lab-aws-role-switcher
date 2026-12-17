#!/usr/bin/env bash
# apply this root (state in backend.hcl, values in terraform.tfvars). Extra args go to terraform.
exec "$(dirname "$0")/../../lib/tf.sh" "$(dirname "$0")" apply "$@"
