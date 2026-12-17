#!/usr/bin/env bash
# One end-to-end run on a real AWS account: create a throwaway role that only you can assume, switch to it with the
# bash functions and the Python CLI, make a console sign-in URL (not opened), then delete the role.
#
#   SOURCE_PROFILE=my-iam-user e2e/real-aws-test.sh
#
# The role has a trust policy for your own IAM user ARN and NO permissions policy: GetCallerIdentity and the
# federation endpoint need none. Output is redacted: account IDs become 111122223333, keys are cut to 4 characters,
# the console link loses its SigninToken. Nothing is written to ~/.aws: the run uses a throwaway HOME.
set -euo pipefail
cd "$(dirname "$0")/.."
TOOL="$PWD"
SRC="${SOURCE_PROFILE:?set SOURCE_PROFILE to an IAM user profile}"
ROLE="${ROLE_NAME:-gazeek-dev-role-switcher-test}"
REGION="${AWS_REGION:-$(aws configure get region --profile "$SRC" || echo us-east-1)}"
AWSR_PY="${AWSR_PY:-$TOOL/.venv/bin/awsr-py}"

CALLER="$(aws sts get-caller-identity --profile "$SRC" --query Arn --output text)"
ACCT="$(cut -d: -f5 <<<"$CALLER")"
case "$CALLER" in arn:aws:iam::*:user/*) ;; *) echo "SOURCE_PROFILE must be an IAM user (the federation endpoint needs AssumeRole called with long-term credentials)"; exit 2 ;; esac
USERNAME="${CALLER##*/}"
redact() { sed -E -e "s/$ACCT/111122223333/g" -e "s#user/$USERNAME#user/alex#g" -e 's/(SigninToken=)[^& ]+/\1<redacted>/g' -e 's/(ASIA|AKIA)[A-Z0-9]{12,}/\1<redacted>/g' -e 's/(ASIA|AKIA)[*]{4}[A-Z0-9]{4}/\1****XXXX/g' -e 's/AROA[A-Z0-9]{12,}/AROA<redacted>/g'; }

echo "Real AWS test, $(date -u '+%d %b %Y %H:%M UTC'), Region $REGION" | redact
TRUST=$(printf '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"AWS":"%s"},"Action":"sts:AssumeRole"}]}' "$CALLER")
aws iam create-role --profile "$SRC" --role-name "$ROLE" --assume-role-policy-document "$TRUST" --max-session-duration 3600 \
  --description "Throwaway: awsr role switcher test; deleted by the same script" \
  --tags Key=Project,Value=gazeek Key=Environment,Value=dev Key=Provisioner,Value=gazeek --query Role.Arn --output text | sed 's/^/created  /' | redact
cleanup() {
  aws iam delete-role --profile "$SRC" --role-name "$ROLE" >/dev/null 2>&1 && echo "deleted  role $ROLE"
  if aws iam get-role --profile "$SRC" --role-name "$ROLE" >/dev/null 2>"$RUN/getrole.err"; then echo "FAIL: role still exists"; else grep -o NoSuchEntity "$RUN/getrole.err" | sed 's/^/get-role /'; fi
  rm -rf "$RUN"
}
RUN="$(mktemp -d)"; trap cleanup EXIT
export RUN
sleep 12  # IAM is eventually consistent: a new role can take a few seconds to be assumable

# In a subshell, so the cleanup above still runs with your own HOME and profiles. A throwaway HOME and config; the
# source keys come from the environment (credential_source = Environment), so the config file names no credentials.
(
eval "$(aws configure export-credentials --profile "$SRC" --format env)"
export HOME="$RUN" AWS_CONFIG_FILE="$RUN/config" AWS_SHARED_CREDENTIALS_FILE="$RUN/no-credentials"
unset AWS_PROFILE
cat >"$AWS_CONFIG_FILE" <<EOF
[profile gazeek-dev-test]
role_arn = arn:aws:iam::$ACCT:role/$ROLE
credential_source = Environment
role_session_name = awsr-real-test
region = $REGION
awsr_env = dev
EOF

echo "-- bash: source bash/awsr.sh; awsr gazeek-dev-test"
bash -c 'source "'"$TOOL"'/bash/awsr.sh"; awsr gazeek-dev-test; echo "prompt: $(awsr_prompt | tr -d "\001\002\033")"; echo "expires: $AWS_CREDENTIAL_EXPIRATION"; url="$(awsr console 2>/dev/null)"; echo "console: ${url:0:150}... (${#url} characters)"' 2>&1 | redact

echo "-- python: awsr-py"
"$AWSR_PY" assume gazeek-dev-test 2>/dev/null | redact
"$AWSR_PY" whoami --profile gazeek-dev-test --json | redact
bash -c 'eval "$("'"$AWSR_PY"'" assume gazeek-dev-test --export)"; echo "exported: AWSR_PROFILE=$AWSR_PROFILE AWS_REGION=$AWS_REGION expiry=$AWS_CREDENTIAL_EXPIRATION"; aws sts get-caller-identity --query Arn --output text' | redact
url="$("$AWSR_PY" console gazeek-dev-test 2>/dev/null)"
echo "console: $url" | redact | cut -c1-220
echo "console URL host and action: $(python3 -c 'import sys,urllib.parse as u; p=u.urlparse(sys.argv[1]); q=u.parse_qs(p.query); print(p.netloc, q["Action"][0], "token-length", len(q["SigninToken"][0]))' "$url")"
)
