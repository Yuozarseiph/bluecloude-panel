#!/usr/bin/env bash
# Supported transition: installed 0.3.0 -> 0.4.0 (management preview).
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo 'Run as your regular SSH user, without sudo.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
[[ $# == 0 && -z $(git status --porcelain --untracked-files=no) ]] || { echo 'Use a clean committed checkout.' >&2; exit 1; }
commit=$(git rev-parse HEAD)
[[ $(cat /etc/hosting-panel/phase0-installed) == 0.3.0 ]] || { echo 'This updater supports 0.3.0 -> 0.4.0 only.' >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/source"
git archive --format=tar "$commit" | tar -xf - -C "$work/source"
cd "$work/source"
printf '[update] Building committed source %s\n' "$commit"
bash installer/build.sh
# The existing root agent binary and contracts are deliberately retained.
sudo bash installer/deploy-management.sh "$work/source/build" "$commit" "$work/source/installer/systemd/hosting-panel-api.service"
printf '\n[update] v0.4.0 active. Existing accounts retained. Open the existing SSH-forwarded HTTPS URL; run tests/test-auth-live.sh separately.\n'
