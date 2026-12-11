#!/usr/bin/env bash
# Independent Phase 1.1 storage validation. Never deploys or changes go.mod.
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo 'Run storage tests as your regular SSH user, without sudo.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    printf "[storage] Source commit: %s\n" "$(git rev-parse HEAD)"
fi
command -v go >/dev/null || { echo 'Go bootstrap toolchain is missing.' >&2; exit 1; }
command -v gcc >/dev/null || { echo 'GCC is required for the independent race test.' >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work/panel-api/internal"
cp -a -- panel-api/internal/storage "$work/panel-api/internal/"
cd "$work"
# Pin test-only dependencies; the Foundation module remains unchanged.
export GOTOOLCHAIN=go1.27.5 GOWORK=off GOFLAGS='' GOPROXY=https://proxy.golang.org GOSUMDB=sum.golang.org GOPRIVATE='' GONOSUMDB='' GONOPROXY=''
cat > go.mod <<'MOD'
module hosting-panel

go 1.26.0

require modernc.org/sqlite v1.64.0
MOD
cat > panel-api/internal/storage/sqlite_driver_test.go <<'GO'
//go:build linux && sqlite_integration

package storage

import _ "modernc.org/sqlite"
GO
printf '\n[storage] Resolve exact test toolchain and driver\n'
go version
[[ $(go env GOVERSION) == go1.27.5 ]] || { echo 'Unexpected Go toolchain.' >&2; exit 1; }
go mod tidy
[[ $(go list -m -f '{{.Version}}' modernc.org/sqlite) == v1.64.0 ]] || { echo 'Unexpected SQLite driver version.' >&2; exit 1; }
go mod verify
printf '\n[storage] Pure-Go SQLite integration tests\n'
CGO_ENABLED=0 go test -mod=readonly -count=1 -tags sqlite_integration -v ./panel-api/internal/storage
printf '\n[storage] Race detector and static analysis\n'
CGO_ENABLED=1 go test -mod=readonly -race -count=1 -tags sqlite_integration ./panel-api/internal/storage
CGO_ENABLED=0 go vet -mod=readonly -tags sqlite_integration ./panel-api/internal/storage
printf '\n[storage] Test dependency manifest (not installed)\n'
cat go.mod
sha256sum go.sum
printf '\nPhase 1.1 storage tests passed. No live panel files were changed.\n'
