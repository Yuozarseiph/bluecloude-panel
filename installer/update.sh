#!/usr/bin/env bash
# Supported: 0.4.1 -> 0.4.2; 0.4.2 hosting-only reconciliation.
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo 'Run as your regular SSH user, without sudo.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
[[ $# == 0 && -z $(git status --porcelain --untracked-files=no) ]] || { echo 'Use a clean committed checkout.' >&2; exit 1; }
commit=$(git rev-parse HEAD)
installed=$(cat /etc/hosting-panel/phase0-installed)
[[ $installed == 0.4.1 || $installed == 0.4.2 ]] || { echo 'This updater supports 0.4.1 -> 0.4.2 or 0.4.2 hosting reconciliation only.' >&2; exit 1; }
[[ $(cat /etc/hosting-panel/port) != 8080 && $(cat /etc/hosting-panel/port) != 8444 ]] || { echo "Panel port conflicts with reserved preview ports 8080/8444." >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/source"
git archive --format=tar "$commit" | tar -xf - -C "$work/source"
cd "$work/source"
if [[ $installed == 0.4.1 ]]; then
    printf '[update] Building committed source %s\n' "$commit"
    bash installer/build.sh
    # The existing root agent binary and contracts are deliberately retained.
    sudo bash installer/deploy-management.sh "$work/source/build" "$commit" "$work/source/installer/systemd/hosting-panel-api.service"
else
    echo '[update] v0.4.2 already active; hosting-only setup, no panel rebuild.'
fi
if ! sudo bash installer/provision-nginx.sh; then
    echo '[update] Panel release retained. Nginx provisioning failed; retry update after resolving the reported issue.' >&2
    exit 1
fi
printf '\n[update] v0.4.2 active. Existing accounts retained. Open the existing SSH-forwarded HTTPS URL; run tests/test-auth-live.sh separately.\n'
