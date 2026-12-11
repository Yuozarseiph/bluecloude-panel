#!/usr/bin/env bash
# Supported transition: installed 0.2.0 -> 0.3.0 (authentication preview).
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo 'Run as your regular SSH user, without sudo.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
[[ -t 0 ]] || { echo 'Run interactively to initialize the administrator.' >&2; exit 1; }
[[ $# == 0 && -z $(git status --porcelain --untracked-files=no) ]] || { echo 'Use a clean committed checkout.' >&2; exit 1; }
commit=$(git rev-parse HEAD)
[[ $(cat /etc/hosting-panel/phase0-installed) == 0.2.0 ]] || { echo 'This updater supports 0.2.0 -> 0.3.0 only.' >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/source"
git archive --format=tar "$commit" | tar -xf - -C "$work/source"
cd "$work/source"
printf '[update] Building committed source %s\n' "$commit"
bash installer/build.sh
# The existing root agent binary and contracts are deliberately retained.
sudo bash installer/deploy-auth.sh "$work/source/build" "$commit" "$work/source/installer/systemd/hosting-panel-api.service"
printf '\n[update] v0.3.0 active. Administrator ready. Open the existing SSH-forwarded HTTPS URL; run tests/test-auth-live.sh separately.\n'
