#!/usr/bin/env bash
# Independent foundation tests. No release deployment or config changes.
set -Eeuo pipefail
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
step(){ printf '\n[foundation] %s\n' "$*"; }
[[ $EUID != 0 ]] || fail 'Run as your regular SSH user, without sudo.'
install_deps=false
case ${1:-} in '') ;; --install-browser-deps) install_deps=true;; *) fail 'Usage: bash tests/test-foundation.sh [--install-browser-deps]';; esac
[[ $# -le 1 ]] || fail 'Too many arguments.'
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
[[ -z $(git status --porcelain --untracked-files=no) ]] || fail 'Commit and pull tracked changes before testing.'
commit=$(git rev-parse HEAD)
[[ $(cat /etc/hosting-panel/phase0-installed) == 0.2.0 ]] || fail 'Expected installed phase 0 release 0.2.0.'
[[ $(readlink -f /opt/hosting-panel/current) == /opt/hosting-panel/releases/0.2.0 ]] || fail 'Unexpected release directory.'
cert=/etc/hosting-panel/tls/cert.pem
manifest=/opt/hosting-panel/current/build-manifest/package-lock.json
[[ -r $cert && -r $manifest ]] || fail 'Missing installed public certificate or dependency manifest.'
port=$(cat /etc/hosting-panel/port)
[[ $port =~ ^[0-9]{4,5}$ ]] && ((10#$port >= 1024 && 10#$port <= 65535)) || fail 'Invalid installed port.'
url="https://127.0.0.1:$port"
for cmd in go gcc git curl openssl tar sha256sum; do
    command -v "$cmd" >/dev/null || fail "Missing $cmd. For Go race tests install gcc and libc6-dev on this test VM."
done
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'rc=$?; printf "ERROR: foundation test failed at line %s (exit %s)\n" "$LINENO" "$rc" >&2' ERR
mkdir "$work/source"
step "Testing committed source: $commit"
git archive --format=tar "$commit" | tar -xf - -C "$work/source"
cd "$work/source"
# Use the exact npm dependency resolution from the already installed UI.
if [[ -f panel-ui/package-lock.json ]]; then
    cmp -s panel-ui/package-lock.json "$manifest" || fail 'Tracked lockfile differs from deployed UI manifest; verify deployment first.'
else
    cp -- "$manifest" panel-ui/package-lock.json
fi
sha256sum panel-ui/package-lock.json
step 'Go unit, contract, race and vet tests'
go version
GOTOOLCHAIN=local CGO_ENABLED=1 bash tests/test-local.sh
step 'Prepare the Node version used for the first successful VM build'
node_version=v22.24.0
if command -v node >/dev/null && command -v npm >/dev/null && [[ $(node --version) == "$node_version" ]]; then
    :
else
    case $(uname -m) in x86_64) arch=x64;; aarch64) arch=arm64;; *) fail 'Unsupported CPU architecture.';; esac
    node_file="node-$node_version-linux-$arch.tar.xz"
    node_url="https://nodejs.org/dist/$node_version"
    curl --proto '=https' --tlsv1.2 -fsSL --retry 2 --connect-timeout 15 --max-time 180 "$node_url/SHASUMS256.txt" -o "$work/SHASUMS256.txt"
    node_line=$(awk -v f="$node_file" '$2==f && $1 ~ /^[a-f0-9]+$/ && length($1)==64 {print $1 "  " $2}' "$work/SHASUMS256.txt")
    [[ -n $node_line && $(printf '%s\n' "$node_line" | wc -l) == 1 ]] || fail 'No unique Node checksum found.'
    curl --proto '=https' --tlsv1.2 -fsSL --retry 2 --connect-timeout 15 --max-time 300 "$node_url/$node_file" -o "$work/$node_file"
    (cd "$work" && printf '%s\n' "$node_line" | sha256sum --check --strict)
    mkdir "$work/node"
    tar -xJf "$work/$node_file" -C "$work/node" --strip-components=1 --no-same-owner
    export PATH="$work/node/bin:$PATH"
fi
node --version
npm --version
cd panel-ui
step 'Install locked UI test dependencies (unprivileged)'
npm ci --no-audit --no-fund
step 'Frontend unit tests'
npm test
step 'Prepare Chromium for Playwright'
if $install_deps; then
    # Explicit opt-in; Playwright may invoke sudo to install OS libraries.
    ./node_modules/.bin/playwright install --with-deps chromium
else
    ./node_modules/.bin/playwright install chromium
fi
step 'Verify live panel TLS and health before browser tests'
curl --noproxy '*' --cacert "$cert" --fail --silent --show-error --max-time 8 "$url/api/v1/health"
printf '\n'
step 'Browser E2E against the installed loopback service'
# These requests target only loopback; do not send them through the Windows VPN.
env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy \
    PANEL_E2E_URL="$url" PANEL_E2E_CERT="$cert" npm run test:e2e
printf '\nFoundation independent tests passed. Commit: %s\n' "$commit"
printf 'This does not certify CI, clean installation, or release acceptance.\n'
