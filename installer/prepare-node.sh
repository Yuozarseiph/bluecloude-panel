#!/usr/bin/env bash
# Source with an absolute temporary directory argument; exports PATH.
set -Eeuo pipefail
if command -v node >/dev/null && command -v npm >/dev/null && [[ $(node --version) == v22.24.0 ]]; then return 0; fi
node_work=$1
case $(uname -m) in x86_64) node_arch=x64;; aarch64) node_arch=arm64;; *) echo 'Unsupported CPU architecture.' >&2; return 1;; esac
node_file="node-v22.24.0-linux-$node_arch.tar.xz"
node_url=https://nodejs.org/dist/v22.24.0
# Retry interrupted transfers (including curl exit 18); output files are regular files.
# Keep TLS and the checksum mandatory; never extract a failed download.
node_download() {
    curl --proto '=https' --tlsv1.2 -fsSL --retry 4 --retry-all-errors --retry-max-time 600 --connect-timeout 15 "$@"
}
printf '[node] Downloading checksums for %s\n' "$node_file"
node_download --max-time 180 "$node_url/SHASUMS256.txt" -o "$node_work/SHASUMS256.txt"
node_line=$(awk -v f="$node_file" '$2==f && $1 ~ /^[a-f0-9]+$/ && length($1)==64 {print $1 "  " $2}' "$node_work/SHASUMS256.txt")
[[ -n $node_line && $(printf '%s\n' "$node_line" | wc -l) == 1 ]]
printf '[node] Downloading %s\n' "$node_file"
node_download --max-time 300 "$node_url/$node_file" -o "$node_work/$node_file"
(cd "$node_work" && printf '%s\n' "$node_line" | sha256sum --check --strict)
mkdir "$node_work/node"
tar -xJf "$node_work/$node_file" -C "$node_work/node" --strip-components=1 --no-same-owner
export PATH="$node_work/node/bin:$PATH"
