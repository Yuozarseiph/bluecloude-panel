#!/usr/bin/env bash
# Supported: 0.5.7/0.5.8/0.5.9/0.5.10/0.5.11/0.5.12/0.5.13/0.5.14/0.5.15/0.5.16/0.5.17/0.5.18/0.5.19/0.5.20/0.5.21/0.5.22/0.5.23/0.5.24/0.5.25 -> 0.5.26; 0.5.26 hosting-only reconciliation.
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo 'Run as your regular SSH user, without sudo.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
[[ $# == 0 && -z $(git status --porcelain --untracked-files=no) ]] || { echo 'Use a clean committed checkout.' >&2; exit 1; }
commit=$(git rev-parse HEAD)
installed=$(cat /etc/hosting-panel/phase0-installed)
case $installed in
    0.5.7|0.5.8|0.5.9|0.5.10|0.5.11|0.5.12|0.5.13|0.5.14|0.5.15|0.5.16|0.5.17|0.5.18|0.5.19|0.5.20|0.5.21|0.5.22|0.5.23|0.5.24|0.5.25) upgrade=1 ;;
    0.5.26) upgrade=0 ;;
    *) echo 'This updater supports 0.5.7, 0.5.8, 0.5.9, 0.5.10, 0.5.11, 0.5.12, 0.5.13, 0.5.14, 0.5.15, 0.5.16, 0.5.17, 0.5.18, 0.5.19, 0.5.20, 0.5.21, 0.5.22, 0.5.23, 0.5.24 or 0.5.25 -> 0.5.26, or 0.5.26 hosting reconciliation only.' >&2; exit 1 ;;
esac
[[ $(cat /etc/hosting-panel/port) != 8080 && $(cat /etc/hosting-panel/port) != 8444 ]] || { echo "Panel port conflicts with reserved preview ports 8080/8444." >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/source"
git archive --format=tar "$commit" | tar -xf - -C "$work/source"
cd "$work/source"
if (( upgrade )); then
    printf '[update] Building committed source %s\n' "$commit"
    bash installer/build.sh
    # Do not stop hosting workers until both built artifacts match the deployment target.
    [[ $(build/panel-api --version) == 0.5.26 && $(build/panel-cli version) == 0.5.26 ]] || { echo 'Build release does not match v0.5.26; existing services left untouched.' >&2; exit 1; }
fi
# Quiesce the socket before switching the release or reserving a domain.
for socket in bluecloude-site-create.socket bluecloude-static-publish.socket; do
    if [[ $(systemctl show -p LoadState --value "$socket") != not-found ]]; then
        sudo systemctl stop "$socket"
    fi
done
if [[ -n $(systemctl list-units --type=service --state=running,activating 'bluecloude-site-create@*.service' 'bluecloude-static-publish@*.service' --no-legend --plain) ]]; then
    sudo systemctl start bluecloude-site-create.socket
    if [[ $(systemctl show -p LoadState --value bluecloude-static-publish.socket) != not-found ]]; then sudo systemctl start bluecloude-static-publish.socket; fi
    echo 'A hosting operation is in progress; retry after it completes.' >&2; exit 1
fi
if (( upgrade )); then
    # The existing root agent binary and contracts are deliberately retained.
    if ! sudo bash installer/deploy-management.sh "$work/source/build" "$commit" "$work/source/installer/systemd/hosting-panel-api.service"; then
        if [[ $(cat /etc/hosting-panel/phase0-installed) == "$installed" && $(readlink -f /opt/hosting-panel/current) == "/opt/hosting-panel/releases/$installed" ]] && systemctl is-active --quiet hosting-panel-api.service; then
            sudo systemctl start bluecloude-site-create.socket bluecloude-static-publish.socket
        fi
        exit 1
    fi
else
    sudo systemctl start hosting-panel-api.service
    echo '[update] v0.5.26 already active; hosting-only setup, no panel rebuild.'
    [[ -f /opt/hosting-panel/current/build-manifest/git-commit && $commit == "$(cat /opt/hosting-panel/current/build-manifest/git-commit)" ]] || echo '[update] Checkout differs from binary build; only hosting scripts are reconciled. Use a new release version for API/UI changes.'
fi
sudo bash installer/provision-panel-domain.sh
if ! sudo bash installer/provision-nginx.sh; then
    echo '[update] Panel release retained. Nginx provisioning failed; retry update after resolving the reported issue.' >&2
    exit 1
fi
sudo bash installer/install-site-worker.sh /opt/hosting-panel/releases/0.5.26
sudo bash installer/provision-mariadb.sh
sudo bash installer/provision-php-extensions.sh
if ! sudo bash installer/provision-php-preview.sh setup; then
    sudo systemctl enable --now bluecloude-site-create.socket bluecloude-static-publish.socket bluecloude-mariadb.socket
    echo '[update] Panel and static hosting retained; PHP preview provisioning failed. Retry update after resolving the reported issue.' >&2
    exit 1
fi
sudo systemctl enable --now bluecloude-site-create.socket bluecloude-static-publish.socket bluecloude-mariadb.socket
# Record infrastructure reconciliation independently of the binary build revision.
printf '%s\n' "$commit" | sudo tee /etc/hosting-panel/hosting-provision-commit >/dev/null
printf '\n[update] v0.5.26 active. Existing accounts retained. Open the existing SSH-forwarded HTTPS URL; run tests/test-auth-live.sh separately.\n'
