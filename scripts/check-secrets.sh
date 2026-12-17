#!/usr/bin/env bash
# Run before every commit: this repo is public. Fails if a tracked or staged file holds an AWS key, a real-looking
# account id, or one of the local files that must never be committed. Uses gitleaks when installed, and always runs
# the grep checks below as well.
set -uo pipefail
cd "$(dirname "$0")/.."
fail=0
files=$(git ls-files -co --exclude-standard 2>/dev/null || find . -type f -not -path './.git/*')
files=$(printf '%s\n' "$files" | grep -vE '(^|/)(node_modules|\.venv|\.terraform|dist)/|\.png$|\.lock\.hcl$|package-lock\.json$' || true)

if command -v gitleaks >/dev/null; then
  gitleaks detect --no-banner --redact --source . || fail=1
fi

# 1. Local-only files that must stay untracked
for f in $files; do
  case "$f" in
    *terraform.tfvars|*backend.hcl|*.tfstate|*.tfstate.*|*/.test-user.local|*/.env.local|*/parameters.json|*/config.json)
      echo "LOCAL FILE NOT IGNORED: $f"; fail=1 ;;
  esac
done

# 2. AWS access keys and secrets
if printf '%s\n' $files | xargs grep -nE '(A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16}' 2>/dev/null | grep -vE 'ASIAMOCK|FAKE|EXAMPLE|ABCDEFGHIJ'; then
  echo "AWS ACCESS KEY ID found"; fail=1
fi
if printf '%s\n' $files | xargs grep -nEi 'aws_secret_access_key\s*[=:]\s*["'\'']?[A-Za-z0-9/+]{40}' 2>/dev/null | grep -viE '(fake|example){3}'; then
  echo "AWS SECRET KEY found"; fail=1
fi

# 3. Twelve-digit account ids, apart from placeholders: AWS's documentation style (111122223333: three runs of four
#    repeated digits), 123456789012 (moto's test account) and 000000000000.
if ! printf '%s\n' $files | xargs perl -ne 'while (/(?<![0-9])([0-9]{12})(?![0-9])/g) { my $id = $1; next if $id =~ /^(\d)\1{3}(\d)\2{3}(\d)\3{3}$/ || $id eq "123456789012" || $id eq "000000000000"; print "$ARGV:$.: $id\n"; $f = 1 } close ARGV if eof; END { exit($f ? 1 : 0) }' 2>/dev/null; then
  echo "POSSIBLE ACCOUNT ID found (above). Replace it with 111122223333 or move it into a gitignored file."; fail=1
fi

[ $fail = 0 ] && echo "check-secrets: clean" || echo "check-secrets: FAILED"
exit $fail
