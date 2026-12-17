#!/usr/bin/env bash
# destroy this root (state in backend.hcl, values in terraform.tfvars). Extra args go to terraform.
exec "$(dirname "$0")/../../lib/tf.sh" "$(dirname "$0")" destroy "$@"
