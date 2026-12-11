#!/usr/bin/env bash
# Build only; no tests, sudo or service changes. Outputs under build/.
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo 'Build as an unprivileged user.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
[[ -f panel-ui/package-lock.json ]] || { echo 'Missing tracked frontend lockfile.' >&2; exit 1; }
[[ -f installer/prepare-auth-go.sh ]] || exit 1
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
trap 'rc=$?; echo "ERROR: build failed at line $LINENO (exit $rc)" >&2' ERR
mkdir "$work/source"
# An update builds an exact committed archive; local source build accepts edits.
for item in go.mod panel-ui panel-api panel-agent panel-cli contracts installer; do
    cp -a -- "$ROOT/$item" "$work/source/"
done
cd "$work/source"
rm -rf -- panel-ui/node_modules panel-ui/dist panel-api/web/dist
mkdir -p panel-api/web/dist
# Keep the embed pattern valid during dependency resolution.
printf 'Build placeholder\n' > panel-api/web/dist/.keep
source installer/prepare-auth-go.sh
source installer/prepare-node.sh "$work"
export CGO_ENABLED=0
mkdir "$work/output"
printf '[build] Go and frontend dependencies verified/pinned\n'
go build -mod=readonly -trimpath -o "$work/output/panel-agent" ./panel-agent/cmd/panel-agent
(cd panel-ui && npm ci --no-audit --no-fund && npm run build)
cp -a panel-ui/dist/. panel-api/web/dist/
go build -mod=readonly -tags phase1_auth -trimpath -o "$work/output/panel-api" ./panel-api/cmd/panel-api
go build -mod=readonly -tags phase1_auth -trimpath -o "$work/output/panel-admin-bootstrap" ./panel-api/cmd/panel-admin-bootstrap
go build -mod=readonly -trimpath -o "$work/output/panel-cli" ./panel-cli/cmd/panel-cli
cp go.mod go.sum panel-ui/package-lock.json "$work/output/"
[[ $("$work/output/panel-api" --version) == 0.5.21 ]]
[[ $("$work/output/panel-cli" version) == 0.5.21 ]]
mkdir -p "$ROOT/build"
for f in panel-agent panel-api panel-admin-bootstrap panel-cli go.mod go.sum package-lock.json; do
    install -m "$([[ $f == panel-* ]] && echo 0755 || echo 0644)" "$work/output/$f" "$ROOT/build/$f"
done
printf '[build] Complete: %s/build\n' "$ROOT"
