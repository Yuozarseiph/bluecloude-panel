#!/usr/bin/env bash
# Preserve current tracked source: update only exact release markers and navigation assertions.
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
git merge-base --is-ancestor b3abe73 HEAD || fail 'Expected v0.5.9 source ancestry (b3abe73).'
files=(installer/build.sh installer/install.sh installer/install-site-worker.sh installer/preview-sites.sh installer/provision-nginx.sh installer/provision-panel-domain.sh installer/provision-php-preview.sh installer/provision-preview-tls.sh installer/rollback.sh installer/site-create-request.py installer/static-publish-request.py panel-api/cmd/panel-api/main.go panel-cli/cmd/panel-cli/main.go tests/test-auth-live.sh tests/test-php-live.sh tests/test-vm.sh)
extra=(panel-ui/e2e/dashboard.spec.ts AGENT.md PLAN.md README.md)
for f in "${files[@]}" "${extra[@]}"; do
 git ls-files --error-unmatch "$f" >/dev/null || fail "Missing tracked source: $f"
 git diff --quiet HEAD -- "$f" || fail "Local changes in $f; preserve them before preparing."
done
# Fail closed on new marker-bearing files; do not silently miss release gates.
while IFS= read -r f; do
 case $f in installer/update.sh|installer/deploy-management.sh) continue;; esac
 found=0
 for known in "${files[@]}"; do [[ $known != "$f" ]] || found=1; done
 (( found )) || fail "Unexpected release marker in $f"
done < <(git grep -l -F '0.5.9' HEAD -- installer panel-api panel-cli tests | sed 's/^HEAD://')
work=$(mktemp -d); trap 'rm -rf -- "$work"' EXIT
for f in "${files[@]}"; do
 mkdir -p "$work/$(dirname "$f")"
 git show "HEAD:$f" > "$work/input"
 grep -Fq '0.5.9' "$work/input" || fail "Missing expected marker in $f"
 sed 's/0\.5\.9/0.5.10/g' "$work/input" > "$work/$f"
 if [[ $f == *.sh ]]; then bash -n "$work/$f"; fi
done
mkdir -p "$work/panel-ui/e2e"
git show HEAD:panel-ui/e2e/dashboard.spec.ts | awk -f tools/home-e2e.awk > "$work/panel-ui/e2e/dashboard.spec.ts"
for f in AGENT.md PLAN.md README.md; do git show "HEAD:$f" > "$work/$f"; done
cat >> "$work/AGENT.md" <<'RULE'

## Account home layout requirement
Keep File Manager account-first; never require a domain dropdown. The target physical home is `/home/<account>/`, with `public_html/` for the explicitly designated primary domain and full domain-name folders for subdomains/additional domains. Custom roots are safe relative paths within that home, configured in Domains only. Enforce account ownership server-side; never trust a UI path or delegated global read permission. See ADR 0021. Physical migration is not active in v0.5.10.
RULE
cat >> "$work/PLAN.md" <<'PLAN'

## v0.5.10 — account-first navigation
- Account-scoped folder navigation and simplified file actions; retain existing API authorization, revision checks and locks. Browser acceptance pending.
- Next mandatory hosting milestone: real Linux account homes, explicit primary domain, default public_html and subdomain folders, safe configurable roots, transactional migration of existing content, Nginx/TLS/PHP/worker integration, and cross-account tests. Do not enable customer-created roots or arbitrary PHP until the isolation boundary is verified. See ADR 0021.
PLAN
cat >> "$work/README.md" <<'DOC'

### v0.5.10 account-first File Manager
Administrators enter a hosting account or Administrator websites; other users start in their own managed website-folder view. Open a folder to manage its files. Website tools contains bulk publication; administrator-only restore remains restricted. The actual document root remains visible in Domains. This release does not move files to Linux account homes or enable custom document roots. See ADR 0021 for the required next migration. Upgrades from 0.5.7, 0.5.8 and 0.5.9 use the unchanged schema v3 ledger and a cold backup.
DOC
for f in "${files[@]}" "${extra[@]}"; do cp -- "$work/$f" "$f"; done
printf 'Release preparation complete. Review git diff, commit and push. Run the normal server updater and live tests separately.\n'
