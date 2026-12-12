#!/usr/bin/env bash
# Independent UI unit suite; no browser, live data or deployment required.
set -Eeuo pipefail
[[ $EUID != 0 && $# == 0 ]] || { echo 'Run as the regular development user.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
[[ -z $(git status --porcelain --untracked-files=no) ]] || { echo 'Commit tracked changes before testing.' >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/source"
git archive --format=tar HEAD | tar -xf - -C "$work/source"
cd "$work/source"
source installer/prepare-node.sh "$work"
cd panel-ui
npm ci --no-audit --no-fund
npm test
