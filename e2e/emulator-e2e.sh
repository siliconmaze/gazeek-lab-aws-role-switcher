#!/usr/bin/env bash
# End-to-end test of awsr against AWS Emulator (https://github.com/aws/aws-emulator): real IAM CreateRole, STS
# AssumeRole (one role, and a role chain) and GetCallerIdentity, through both the bash functions (in bash and zsh)
# and the Python CLI. The federation endpoint is a local stub, because the emulator has no console.
#
#   EMULATOR_PORT=9297 e2e/emulator-e2e.sh        (emulator already running, as in its user guide)
#
# It uses a throwaway HOME so it never reads or writes your real ~/.aws, and it prints no secret.
set -euo pipefail
cd "$(dirname "$0")/.."
TOOL="$PWD"
PORT="${EMULATOR_PORT:-9297}"
EMU="$HOME/.aws/emulator/$PORT"
PY="${PYTHON:-$TOOL/.venv/bin/python}"
AWSR_PY="${AWSR_PY:-$TOOL/.venv/bin/awsr-py}"
RUN="$TOOL/e2e/.run"; rm -rf "$RUN"; mkdir -p "$RUN/home/.aws"
pass=0; fail=0
ok()   { pass=$((pass + 1)); printf '  PASS  %s\n' "$*"; }
bad()  { fail=$((fail + 1)); printf '  FAIL  %s\n' "$*"; }
check() { local what="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$what"; else bad "$what"; fi; }

# --- the emulator's own settings (AWS Emulator User Guide), then a private HOME ---
export AWS_ENDPOINT_URL="https://127.0.0.1:$PORT" AWS_CA_BUNDLE="$EMU/ca.pem" AWS_SHARED_CREDENTIALS_FILE="$EMU/emulator_credentials"
export AWS_EC2_METADATA_DISABLED=true AWS_DISABLE_HOST_PREFIX_INJECTION=true AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_PROFILE
export HOME="$RUN/home" AWS_CONFIG_FILE="$RUN/home/.aws/config"
ACCT=000000000000
cat >"$AWS_CONFIG_FILE" <<EOF
[default]
region = us-east-1

[profile dev-admin]
role_arn = arn:aws:iam::$ACCT:role/awsr-e2e-dev-admin
source_profile = default
region = us-east-1

[profile prod-readonly]
role_arn = arn:aws:iam::$ACCT:role/awsr-e2e-prod-readonly
source_profile = default
region = us-east-1

[profile prod-deployer]
role_arn = arn:aws:iam::$ACCT:role/awsr-e2e-deployer
source_profile = prod-readonly
role_session_name = e2e-deploy
region = us-east-1
awsr_env = prod
EOF

echo "AWS Emulator on :$PORT  ($(date -u '+%d %b %Y %H:%M UTC'))"
aws sts get-caller-identity --query Arn --output text >/dev/null || { echo "emulator not reachable on :$PORT"; exit 2; }

TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"AWS":"arn:aws:iam::'$ACCT':root"},"Action":"sts:AssumeRole"}]}'
for r in awsr-e2e-dev-admin awsr-e2e-prod-readonly awsr-e2e-deployer; do
  aws iam delete-role --role-name "$r" >/dev/null 2>&1 || true
  aws iam create-role --role-name "$r" --assume-role-policy-document "$TRUST" --max-session-duration 3600 >/dev/null
done
ok "IAM CreateRole x3"
cleanup() {
  for r in awsr-e2e-dev-admin awsr-e2e-prod-readonly awsr-e2e-deployer; do aws iam delete-role --role-name "$r" >/dev/null 2>&1 || true; done
  [ -n "${STUB_PID:-}" ] && kill "$STUB_PID" 2>/dev/null || true
}
trap cleanup EXIT

# --- a stub federation endpoint: checks the Session JSON's shape, answers a fixed SigninToken ---
"$PY" - "$RUN/stub.port" "$RUN/stub.log" <<'PY' &
import json, sys, urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        s = json.loads(q["Session"][0])
        shape = sorted(s) == ["sessionId", "sessionKey", "sessionToken"] and all(s.values())
        open(sys.argv[2], "a").write(f"{q['Action'][0]} session-shape-ok={shape}\n")
        body = json.dumps({"SigninToken": "STUBTOKEN"}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)
srv = HTTPServer(("127.0.0.1", 0), H)
open(sys.argv[1], "w").write(str(srv.server_address[1]))
srv.serve_forever()
PY
STUB_PID=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$RUN/stub.port" ] && break; sleep 0.3; done
export AWSR_FEDERATION_ENDPOINT="http://127.0.0.1:$(cat "$RUN/stub.port")/federation"

# --- bash and zsh: the same script, sourced ---
for SH in bash zsh; do
  command -v "$SH" >/dev/null || { echo "  SKIP  $SH not installed"; continue; }
  echo "-- $SH: source bash/awsr.sh"
  out="$("$SH" -c '
    source "'"$TOOL"'/bash/awsr.sh"
    awsr ls | grep -c "dev-admin\|prod-readonly\|prod-deployer"
    awsr dev-admin >/dev/null
    echo "ARN=$(aws sts get-caller-identity --query Arn --output text)"
    echo "PROFILE=$AWSR_PROFILE ENV=$AWSR_ENV EXP=${AWS_CREDENTIAL_EXPIRATION:+set} LEFT=$(_awsr_seconds_left)"
    echo "BADGE=$(awsr_prompt | tr -d "\001\002\033" )"
    awsr prod-deployer >/dev/null
    echo "CHAIN=$(aws sts get-caller-identity --query Arn --output text)"
    echo "BADGE2=$(awsr_prompt | tr -d "\001\002\033")"
    echo "CONSOLE=$(awsr console 2>/dev/null)"
    awsr <<<2 >/dev/null 2>&1
    echo "MENU=$AWSR_PROFILE"
    awsr clear 2>/dev/null; echo "CLEARED=${AWS_ACCESS_KEY_ID:-none}"
    awsr nope 2>&1 | head -1
  ' 2>&1)"
  printf '%s\n' "$out" | sed 's/^/     | /' | grep -v 'CONSOLE=' || true
  check "$SH: awsr ls shows the 3 profiles" grep -qx 3 <<<"$(printf '%s\n' "$out" | head -1)"
  check "$SH: awsr dev-admin assumes the role" grep -q "ARN=arn:aws:sts::$ACCT:assumed-role/awsr-e2e-dev-admin/" <<<"$out"
  check "$SH: profile, env and expiry exported" grep -qE "PROFILE=dev-admin ENV=dev EXP=set LEFT=[0-9]+" <<<"$out"
  check "$SH: prompt badge" grep -q "BADGE=.*\[dev dev-admin [0-9]*m\]" <<<"$out"
  check "$SH: role chain prod-readonly -> deployer" grep -q "CHAIN=arn:aws:sts::$ACCT:assumed-role/awsr-e2e-deployer/e2e-deploy" <<<"$out"
  check "$SH: production badge" grep -q "BADGE2=.*1;37;41m.*\[prod prod-deployer" <<<"$out"
  check "$SH: console URL from the federation flow" grep -q "CONSOLE=http://127.0.0.1:.*/federation?Action=login&Issuer=.*&SigninToken=STUBTOKEN" <<<"$out"
  check "$SH: numbered menu without fzf" grep -q "MENU=prod-readonly" <<<"$out"
  check "$SH: awsr clear" grep -q "CLEARED=none" <<<"$out"
  check "$SH: unknown profile is refused" grep -q "no profile named 'nope'" <<<"$out"
done

# --- the Python CLI ---
echo "-- python: awsr-py"
check "awsr-py list --json" bash -c "'$AWSR_PY' list --json | '$PY' -c 'import json,sys; assert len(json.load(sys.stdin)) == 4'"
pyout="$(bash -c "eval \"\$('$AWSR_PY' assume dev-admin --export)\"; aws sts get-caller-identity --query Arn --output text; echo \"P=\$AWSR_PROFILE\"")"
printf '%s\n' "$pyout" | sed 's/^/     | /'
check "awsr-py assume --export, eval, then the AWS CLI uses it" grep -q "assumed-role/awsr-e2e-dev-admin/" <<<"$pyout"
check "awsr-py whoami --json for the chained profile" bash -c "'$AWSR_PY' whoami --profile prod-deployer --json | grep -q 'assumed-role/awsr-e2e-deployer/e2e-deploy'"
check "awsr-py assume --json is credential_process format" bash -c "'$AWSR_PY' assume prod-readonly --json | '$PY' -c 'import json,sys; d=json.load(sys.stdin); assert d[\"Version\"]==1 and d[\"Expiration\"]'"
check "awsr-py console (stub federation endpoint)" bash -c "'$AWSR_PY' console dev-admin 2>/dev/null | grep -q 'SigninToken=STUBTOKEN'"
check "the CLI cache holds the assumed roles (no credentials file written)" bash -c "ls '$HOME/.aws/cli/cache/'*.json >/dev/null && [ ! -e '$HOME/.aws/credentials' ]"
check "federation stub saw a well-formed session every time" bash -c "! grep -q 'session-shape-ok=False' '$RUN/stub.log' && grep -c getSigninToken '$RUN/stub.log' | grep -qx 3"

echo "-- $pass passed, $fail failed"
[ "$fail" -eq 0 ]
