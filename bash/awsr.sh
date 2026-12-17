# awsr: switch AWS roles in your current shell. Source it from ~/.bashrc or ~/.zshrc:
#
#   source /path/to/awsr.sh
#
# It reads your profiles from ~/.aws/config (or AWS_CONFIG_FILE) and asks the AWS CLI for the credentials, so the
# CLI's own caches (~/.aws/cli/cache, ~/.aws/sso/cache) are the only place anything is kept. It never writes
# ~/.aws/credentials. Needs the AWS CLI v2 and curl; fzf is optional.
#
#   awsr                 pick a profile (fzf, or a numbered menu) and assume it
#   awsr <profile>       assume that profile
#   awsr ls              list profiles, grouped by environment
#   awsr whoami          who you are now, and when the session expires
#   awsr console [--open]  a console sign-in link for the current credentials
#   awsr clear           forget the exported credentials
#   awsr ui | web        the Python terminal UI or local web UI (pip install awsr)
#   awsr_prompt          a prompt badge: PS1='$(awsr_prompt)'"$PS1"

AWSR_VERSION="0.1.0"
: "${AWSR_FEDERATION_ENDPOINT:=https://signin.aws.amazon.com/federation}"

_awsr_err() { printf 'awsr: %s\n' "$*" >&2; }

_awsr_config() { printf '%s' "${AWS_CONFIG_FILE:-$HOME/.aws/config}"; }

# One line per profile: env<TAB>name<TAB>account<TAB>role<TAB>region<TAB>kind
_awsr_profiles() {
  local cfg; cfg="$(_awsr_config)"
  [ -r "$cfg" ] || { _awsr_err "no config file at $cfg"; return 1; }
  awk '
    function flush() {
      if (name == "") return
      kind = "base"
      if (acct != "" || srole != "") { kind = "sso"; role = srole }
      else if (arn != "") { kind = "assume"; n = split(arn, a, ":"); acct = a[5]; r = a[6]; sub(/^role\//, "", r); sub(/.*\//, "", r); role = r }
      else if (proc != "") kind = "process"
      e = tolower(env)
      if (e == "") {
        l = tolower(name)
        if (l ~ /(^|[-_.])(prod|production|prd|live)($|[-_.])/) e = "prod"
        else if (l ~ /(^|[-_.])(stag|stage|staging|uat|preprod|qa)($|[-_.])/) e = "staging"
        else if (l ~ /(^|[-_.])(dev|develop|development|test)($|[-_.])/) e = "dev"
        else if (l ~ /(^|[-_.])(sandbox|sbx|play|lab)($|[-_.])/) e = "sandbox"
        else e = "other"
      }
      printf "%s\t%s\t%s\t%s\t%s\t%s\n", e, name, (acct == "" ? "-" : acct), (role == "" ? "-" : role), (region == "" ? "-" : region), kind
    }
    /^[ \t]*\[/ {
      flush(); name = ""; acct = ""; srole = ""; arn = ""; role = ""; region = ""; env = ""; proc = ""
      s = $0; gsub(/^[ \t]*\[[ \t]*|[ \t]*\][ \t]*$/, "", s)
      if (s == "default") name = "default"
      else if (s ~ /^profile[ \t]+/) { sub(/^profile[ \t]+/, "", s); name = s }
      next
    }
    name != "" && /=/ {
      k = $0; sub(/=.*/, "", k); gsub(/[ \t]/, "", k)
      v = $0; sub(/^[^=]*=[ \t]*/, "", v); sub(/[ \t]+$/, "", v)
      if (k == "sso_account_id") acct = v
      else if (k == "sso_role_name") srole = v
      else if (k == "role_arn") arn = v
      else if (k == "region") region = v
      else if (k == "awsr_env") env = v
      else if (k == "credential_process") proc = v
    }
    END { flush() }
  ' "$cfg" | awk -F'\t' '{ r = ($1=="prod")?0:($1=="staging")?1:($1=="dev")?2:($1=="sandbox")?3:4; print r "\t" $0 }' \
    | sort -t "$(printf '\t')" -k1,1n -k3,3 | cut -f2-
}

_awsr_colour() {
  case "$1" in
    prod) printf '\033[1;37;41m' ;; staging) printf '\033[30;43m' ;; dev) printf '\033[30;42m' ;;
    sandbox) printf '\033[30;46m' ;; *) printf '\033[30;47m' ;;
  esac
}

_awsr_ls() {
  local env name acct role region kind last=""
  _awsr_profiles | while IFS="$(printf '\t')" read -r env name acct role region kind; do
    if [ "$env" != "$last" ]; then
      printf '\n%b %s %b\n' "$(_awsr_colour "$env")" "$(printf '%s' "$env" | tr '[:lower:]' '[:upper:]')" '\033[0m'
      last="$env"
    fi
    printf '  %-26s %-13s %-26s %-12s %s\n' "$name" "$acct" "$role" "$region" "$kind"
  done
  printf '\n'
}

_awsr_pick() {
  local lines; lines="$(_awsr_profiles)" || return 1
  [ -n "$lines" ] || { _awsr_err "no profiles in $(_awsr_config)"; return 1; }
  if command -v fzf >/dev/null 2>&1 && [ -t 0 ]; then
    printf '%s\n' "$lines" | awk -F'\t' '{printf "%-8s %-26s %-13s %-24s %s\n", $1, $2, $3, $4, $5}' \
      | fzf --height=40% --reverse --prompt='role> ' --header='ENV      PROFILE                    ACCOUNT       ROLE                     REGION' \
      | awk '{print $2}'
    return
  fi
  local i=0 env name acct role region kind ans
  while IFS="$(printf '\t')" read -r env name acct role region kind; do
    i=$((i + 1))
    printf '%3d) %-8s %-26s %-13s %s\n' "$i" "$env" "$name" "$acct" "$role" >&2
  done <<EOF
$lines
EOF
  printf 'Profile number: ' >&2
  read -r ans || return 1
  case "$ans" in ''|*[!0-9]*) _awsr_err "not a number"; return 1 ;; esac
  printf '%s\n' "$lines" | sed -n "${ans}p" | cut -f2
}

_awsr_is_sso() {
  aws configure get sso_session --profile "$1" >/dev/null 2>&1 || aws configure get sso_start_url --profile "$1" >/dev/null 2>&1
}

_awsr_assume() {
  local profile="$1" out errf key val env region
  _awsr_profiles | cut -f2 | grep -qx -- "$profile" || { _awsr_err "no profile named '$profile' in $(_awsr_config)"; return 2; }
  errf="$(mktemp "${TMPDIR:-/tmp}/awsr.XXXXXX")"
  # The AWS CLI resolves the profile (SSO, assume role, MFA prompt, credential_process) and caches what it gets.
  if ! out="$(aws configure export-credentials --profile "$profile" --format env-no-export 2>"$errf")"; then
    if _awsr_is_sso "$profile" && grep -qiE 'sso|token|expired' "$errf"; then
      _awsr_err "IAM Identity Center sign-in needed for '$profile': running aws sso login"
      aws sso login --profile "$profile" >&2 || { rm -f "$errf"; return 3; }
      out="$(aws configure export-credentials --profile "$profile" --format env-no-export 2>"$errf")" || { cat "$errf" >&2; rm -f "$errf"; return 1; }
    else
      cat "$errf" >&2; rm -f "$errf"; return 1
    fi
  fi
  rm -f "$errf"
  unset AWS_PROFILE AWS_SESSION_TOKEN AWS_CREDENTIAL_EXPIRATION
  # Only the four expected names are exported; nothing from the output is eval'd.
  while IFS='=' read -r key val; do
    case "$key" in
      AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN|AWS_CREDENTIAL_EXPIRATION) export "$key=$val" ;;
    esac
  done <<EOF
$out
EOF
  env="$(_awsr_profiles | awk -F'\t' -v p="$profile" '$2 == p {print $1}')"
  region="$(aws configure get region --profile "$profile" 2>/dev/null)"
  export AWSR_PROFILE="$profile" AWSR_ENV="${env:-other}"
  if [ -n "$region" ]; then export AWS_REGION="$region" AWS_DEFAULT_REGION="$region"; fi
  _awsr_whoami
}

# Seconds until AWS_CREDENTIAL_EXPIRATION (the CLI writes it in UTC), or nothing.
_awsr_seconds_left() {
  [ -n "$AWS_CREDENTIAL_EXPIRATION" ] || return 0
  local ts="${AWS_CREDENTIAL_EXPIRATION:0:19}" exp now
  exp="$(date -u -d "$ts" +%s 2>/dev/null || date -u -j -f '%Y-%m-%dT%H:%M:%S' "$ts" +%s 2>/dev/null)" || return 0
  now="$(date -u +%s)"
  printf '%s' $((exp > now ? exp - now : 0))
}

_awsr_fmt_left() {
  local s="$1"
  [ -n "$s" ] || { printf 'no expiry'; return; }
  if [ "$s" -ge 3600 ]; then printf '%dh %02dm' $((s / 3600)) $((s % 3600 / 60)); else printf '%dm %02ds' $((s / 60)) $((s % 60)); fi
}

_awsr_whoami() {
  local arn left
  arn="$(aws sts get-caller-identity --query Arn --output text)" || return 1
  left="$(_awsr_seconds_left)"
  printf '%b %s %b %s\n' "$(_awsr_colour "${AWSR_ENV:-other}")" "${AWSR_PROFILE:-exported keys}" '\033[0m' "$arn"
  printf '  key %s****  expires in %s\n' "$(printf '%s' "$AWS_ACCESS_KEY_ID" | cut -c1-4)" "$(_awsr_fmt_left "$left")"
}

_awsr_urlencode() {
  local LC_ALL=C s="$1" out="" c i
  for ((i = 0; i < ${#s}; i++)); do
    c="${s:$i:1}"
    case "$c" in
      [a-zA-Z0-9.~_-]) out+="$c" ;;
      *) out+="$(printf '%%%02X' "'$c")" ;;
    esac
  done
  printf '%s' "$out"
}

_awsr_console() {
  local open=0 session req resp token dest url
  [ "$1" = "--open" ] && open=1
  [ -n "$AWS_SESSION_TOKEN" ] || { _awsr_err "assume a role first: a console link needs temporary credentials"; return 1; }
  session="$(printf '{"sessionId":"%s","sessionKey":"%s","sessionToken":"%s"}' "$AWS_ACCESS_KEY_ID" "$AWS_SECRET_ACCESS_KEY" "$AWS_SESSION_TOKEN")"
  req="$AWSR_FEDERATION_ENDPOINT?Action=getSigninToken&Session=$(_awsr_urlencode "$session")"
  # The request URL holds the secret key, so curl reads it from stdin, not from its command line (ps can see that).
  resp="$(printf 'url = "%s"\n' "$req" | curl -sS --fail --max-time 15 -K -)" || { _awsr_err "the federation endpoint refused the request"; return 1; }
  token="$(printf '%s' "$resp" | sed -n 's/.*"SigninToken"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')"
  [ -n "$token" ] || { _awsr_err "no SigninToken in the answer"; return 1; }
  if [ -n "$AWS_REGION" ]; then dest="https://$AWS_REGION.console.aws.amazon.com/console/home?region=$AWS_REGION"; else dest="https://console.aws.amazon.com/"; fi
  url="$AWSR_FEDERATION_ENDPOINT?Action=login&Issuer=$(_awsr_urlencode "https://gazeek.com/blog/aws-role-switcher-cli")&Destination=$(_awsr_urlencode "$dest")&SigninToken=$token"
  if [ "$open" = 1 ]; then
    if command -v open >/dev/null 2>&1; then open "$url"; else xdg-open "$url" >/dev/null 2>&1; fi
    _awsr_err "opened the console (the link works for 15 minutes)"
  else
    printf '%s\n' "$url"
    _awsr_err "this link signs anyone in as this role for 15 minutes: don't paste it anywhere"
  fi
}

_awsr_clear() {
  unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_CREDENTIAL_EXPIRATION AWSR_PROFILE AWSR_ENV
  _awsr_err "cleared the exported credentials from this shell"
}

# A prompt badge, red for production: [prod team-admin 42m]
awsr_prompt() {
  [ -n "$AWSR_PROFILE" ] && [ -n "$AWS_ACCESS_KEY_ID" ] || return 0
  local left c reset
  left="$(_awsr_seconds_left)"
  case "${AWSR_ENV:-other}" in prod) c='1;37;41' ;; staging) c='30;43' ;; dev) c='30;42' ;; sandbox) c='30;46' ;; *) c='30;47' ;; esac
  if [ -n "$ZSH_VERSION" ]; then c="%{\033[${c}m%}"; reset='%{\033[0m%}'; else c="\001\033[${c}m\002"; reset='\001\033[0m\002'; fi
  if [ -n "$left" ] && [ "$left" -eq 0 ]; then
    printf '%b' "${c}[${AWSR_ENV} ${AWSR_PROFILE} expired]${reset} "
  else
    printf '%b' "${c}[${AWSR_ENV} ${AWSR_PROFILE}${left:+ $((left / 60))m}]${reset} "
  fi
}

awsr() {
  local cmd="${1:-}" picked
  case "$cmd" in
    ""|pick) picked="$(_awsr_pick)" && [ -n "$picked" ] && _awsr_assume "$picked" ;;
    ls|list) _awsr_ls ;;
    whoami|who|status) [ -n "$AWS_ACCESS_KEY_ID" ] || { _awsr_err "nothing assumed in this shell"; return 1; }; _awsr_whoami ;;
    console) shift; _awsr_console "$@" ;;
    clear|off) _awsr_clear ;;
    ui) shift; local out; out="$(awsr-py ui --export "$@")" || return; [ -n "$out" ] && eval "$out" && _awsr_whoami ;;
    web) shift; awsr-py web "$@" ;;
    -h|--help|help) sed -n '2,17p' "${AWSR_SH:-${BASH_SOURCE[0]:-${(%):-%x}}}" 2>/dev/null | sed 's/^# \{0,1\}//' ;;
    -v|--version) printf 'awsr %s\n' "$AWSR_VERSION" ;;
    *) _awsr_assume "$cmd" ;;
  esac
}

if [ -n "$BASH_VERSION" ]; then AWSR_SH="${BASH_SOURCE[0]}"; elif [ -n "$ZSH_VERSION" ]; then AWSR_SH="${(%):-%x}"; fi
