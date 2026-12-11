#!/usr/bin/env bash
# Source in a disposable, unprivileged source tree. No live state changes.
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo 'Resolve Go dependencies as an unprivileged user.' >&2; exit 1; }
export GOTOOLCHAIN=go1.27.5 GOWORK=off GOFLAGS='' GOPROXY=https://proxy.golang.org GOSUMDB=sum.golang.org GOPRIVATE='' GONOSUMDB='' GONOPROXY=''
cat > go.mod <<'MOD'
module hosting-panel

go 1.27.5

require (
    modernc.org/sqlite v1.64.0
    golang.org/x/crypto v0.61.0
    golang.org/x/term v0.49.0
)
MOD
# Match the independently verified identity/session dependency graph on the VM.
[[ $(go env GOVERSION) == go1.27.5 ]]
go mod tidy
[[ $(sha256sum go.sum | awk '{print $1}') == ffe7e4522a1bb51a781be0a56c2969b036f2d28e85962b71d9036696fc18419b ]] || { echo 'Go checksum manifest differs from the verified session test. Stop for review.' >&2; sha256sum go.sum >&2; exit 1; }
for pair in 'modernc.org/sqlite v1.64.0' 'golang.org/x/crypto v0.61.0' 'golang.org/x/term v0.49.0' 'golang.org/x/sys v0.51.0'; do
    read -r module version <<< "$pair"
    [[ $(go list -m -f '{{.Version}}' "$module") == "$version" ]] || { echo "Unexpected version of $module" >&2; exit 1; }
done
go mod verify
