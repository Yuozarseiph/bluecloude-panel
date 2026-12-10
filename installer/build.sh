#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo 'Build as an unprivileged user.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
[[ -f panel-ui/package-lock.json ]] || { echo "Missing panel-ui/package-lock.json; restore the reviewed Git lockfile." >&2; exit 1; }
[[ $(node --version) == v22.24.0 ]] || { echo "Use Node v22.24.0 for the foundation build." >&2; exit 1; }
export GOTOOLCHAIN=local CGO_ENABLED=0
mkdir -p build
# Root agent is built before any third-party JavaScript dependency is executed.
go build -trimpath -o build/panel-agent ./panel-agent/cmd/panel-agent
(cd panel-ui && npm ci --no-audit --no-fund && npm run build)
rm -rf panel-api/web/dist
mkdir -p panel-api/web/dist
cp -a panel-ui/dist/. panel-api/web/dist/
go build -trimpath -o build/panel-api ./panel-api/cmd/panel-api
go build -trimpath -o build/panel-cli ./panel-cli/cmd/panel-cli
