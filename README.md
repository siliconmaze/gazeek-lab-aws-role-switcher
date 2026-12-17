# awsr: an AWS role switcher for your team

**Switch AWS accounts and roles in one keystroke, from the profiles you already have.** `awsr` reads your team's
`~/.aws/config`, signs you in to AWS IAM Identity Center when your session has expired, assumes the role, and tells you
who you are and how long you have left. Production shows in red, everywhere.

Three ways to use it, one set of profiles:

- **bash / zsh functions**: `awsr prod-readonly` exports the role into your current shell; `awsr` alone opens a picker.
- **A terminal UI**: a searchable list grouped by environment, with the identity and a live countdown.
- **A local web UI**: the same, in your browser, on `127.0.0.1` only.

It is built on the AWS CLI's and botocore's own credential providers, so it never stores a credential of its own: the
CLI's caches (`~/.aws/cli/cache`, `~/.aws/sso/cache`) are the only place anything is kept, and `~/.aws/credentials`
is never written.

Written for the Gazeek series on AWS sign-in for teams:
[1. AWS sign-in strategies for teams](https://gazeek.com/blog/aws-sign-in-strategies-for-teams) ·
[2. How AWS assume role works](https://gazeek.com/blog/how-aws-assume-role-works) ·
[3. Build this tool, step by step](https://gazeek.com/blog/aws-role-switcher-cli).
More hands-on cloud training at [gazeek.com](https://gazeek.com).

![The terminal UI after assuming a production role through a role chain](docs/screenshots/tui-prod-search.png)

## What it does

| | bash `awsr` | terminal UI | web UI |
|---|---|---|---|
| Profiles grouped by environment, searchable | `awsr ls`, fzf picker | yes | yes |
| IAM Identity Center sign-in when expired | `aws sso login`, then retries | `l` | automatic |
| Assume a role (also role chains and MFA) | `awsr <profile>` | Enter | Assume |
| Export into your shell | yes | `x` with `awsr ui` | Copy exports |
| Who am I, expiry countdown | `awsr whoami`, prompt badge | always on screen | always on screen |
| Console sign-in link | `awsr console [--open]` | `c` | Open console |

## Install

You need the AWS CLI version 2 and Python 3.10 or later. `fzf` is optional.

```bash
git clone https://github.com/siliconmaze/gazeek-lab-aws-role-switcher.git
cd gazeek-lab-aws-role-switcher
python3 -m venv .venv && .venv/bin/pip install -e .      # gives you awsr-py
echo "source $PWD/bash/awsr.sh" >> ~/.zshrc               # or ~/.bashrc
echo "export PATH=\"$PWD/.venv/bin:\$PATH\"" >> ~/.zshrc
```

Add the prompt badge if you like it:

```bash
# bash
PS1='$(awsr_prompt)'"$PS1"
# zsh
setopt prompt_subst; PROMPT='$(awsr_prompt)'"$PROMPT"
```

## Configure

`awsr` has no config of its own. It reads the profiles in `~/.aws/config` (or `AWS_CONFIG_FILE`), exactly as the AWS
CLI does. [`examples/config.example`](examples/config.example) is a team config to copy from: an IAM Identity Center
`sso-session` with three accounts, a read-only identity that steps up to an admin role with MFA, and a role chain.

The environment of each profile comes from its name (`prod-`, `staging-`, `dev-`, `sandbox-`), or from an
`awsr_env = prod` line in the profile, which the AWS CLI ignores.

Keep account-specific files out of git: only `*.example` files are committed here.

## Use

```bash
awsr                     # pick a profile and assume it
awsr prod-readonly       # assume this one
awsr whoami              # [prod prod-readonly 58m] arn:aws:sts::111122223333:assumed-role/ReadOnly/alex
awsr console --open      # the AWS console, signed in as this role
awsr clear               # forget it

awsr ui                  # the terminal UI; press x to exit with the role exported
awsr web                 # the web UI on http://127.0.0.1:5188 (prints a one-time link)

awsr-py assume dev-admin --export      # for scripts: eval "$(...)"
awsr-py assume dev-admin --json        # credential_process format
awsr-py list --json
```

![The web UI at desktop width, in production](docs/screenshots/web-1280-prod.png)

## How it is built

```
bash/awsr.sh          the shell functions (bash and zsh)
src/awsr/core/        profiles, credentials, console URL, exports: no UI code, reusable on a server
src/awsr/tui.py       the terminal UI (Textual)
src/awsr/web/         the local web UI (standard library http.server, one HTML page)
src/awsr/cli.py       awsr-py
tests/                pytest, with moto for STS and stubs for IAM Identity Center and the federation endpoint
e2e/                  end-to-end runs: AWS Emulator, and one real AWS account
```

## Design 2: the team portal (serverless)

When one person's switcher isn't enough, the same tool grows into a shared portal: one sign-in for the team, roles
granted by group, no long-term keys on laptops, and every switch recorded in AWS CloudTrail under the person's name
(SourceIdentity). The walk-through is part 4 of the series.

```
web/                       Vite + React + TypeScript page (S3 + CloudFront), Cognito sign-in with PKCE
api/                       Python Lambda behind an API Gateway HTTP API with a JWT authorizer; reuses src/awsr/core
infra/demo-roles/          Terraform: two demo roles to switch into
infra/portal/              Terraform: Cognito, API Gateway, Lambda, S3, CloudFront
infra/github-oidc/         GitHub Actions sign-in to AWS with OIDC, as Terraform or as a CloudFormation template
.github/workflows/         plan on pull requests, deploy from main behind the dev environment
scripts/check-secrets.sh   run before every commit (also the pre-commit hook in .githooks/)
```

Everything account-specific stays local: copy each `*.example` file without `.example` and fill it in. The repo holds
no secrets and no account numbers; GitHub Actions signs in with OIDC, so GitHub stores no AWS keys.

One thing to check first: GitHub repositories created after 15 Jul 2026 sign in with an immutable OIDC subject,
`repo:OWNER@OWNER-ID/REPO@REPO-ID`, and a trust policy that names only `repo:OWNER/REPO` never matches it. Copy the
form your repo uses into `github_subject_prefix` (Terraform) or `GitHubSubjectPrefix` (CloudFormation):

```bash
gh api repos/OWNER/REPO/actions/oidc/customization/sub --jq .sub_claim_prefix
```

```bash
cd infra && ./deploy.sh      # demo roles, portal, web build and upload
./teardown.sh                # removes everything again
```

## Security notes

- Credentials live in your shell's environment, in the `awsr-py` process's memory and in the AWS CLI's own caches.
  Nothing else is written.
- The console link signs anyone in as the role for 15 minutes: treat it like a password. `awsr` never logs it.
- The web UI binds to 127.0.0.1, needs a random per-run key on every API call, checks the `Host` and `Origin`
  headers (against DNS rebinding and other sites), accepts only JSON, and never shows a secret: keys are masked, and
  Copy exports goes straight to the clipboard.
- The bash `awsr console` passes the request to `curl` on standard input, so the secret key never appears in `ps`.
- A console link needs credentials from `AssumeRole`; AWS documents that the call must be made with an IAM user's
  long-term credentials, or the federation endpoint fails.

## Tested

- `pytest`: 42 tests (profiles, credentials with moto, IAM Identity Center sign-in retry, MFA, the federation flow,
  every web UI guard, the terminal UI with Textual's test pilot). Last run: [docs/pytest-run.txt](docs/pytest-run.txt).
- [`e2e/emulator-e2e.sh`](e2e/emulator-e2e.sh): 28 checks against [AWS Emulator](https://github.com/aws/aws-emulator):
  real IAM CreateRole, STS AssumeRole (with a role chain) and GetCallerIdentity, through bash, zsh and Python.
  [docs/emulator-e2e-run.txt](docs/emulator-e2e-run.txt).
- [`e2e/real-aws-test.sh`](e2e/real-aws-test.sh): one throwaway role on a real account, assumed with both tools, a
  console link made, the role deleted. [docs/real-aws-run.txt](docs/real-aws-run.txt) (redacted).

## Licence

MIT. Made by [Gazeek Labs](https://gazeek.com).
