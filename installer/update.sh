#!/usr/bin/env bash
# Reviewed source update: explicit server revision or disposable development workflow.
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo 'Run as your regular SSH user, without sudo.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
[[ -z $(git status --porcelain --untracked-files=no) ]] || { echo 'Use a clean committed checkout.' >&2; exit 1; }
commit=$(git rev-parse HEAD)
source "$ROOT/installer/deployment-profile.sh"
profile=$(bluecloude_profile)
case $profile in
    server)
        [[ ${BLUECLOUDE_DEVELOPMENT_VM:-} != 1 && $# == 2 && $1 == --commit && $2 =~ ^[0-9a-f]{40}$ && $2 == "$commit" ]] || { echo 'Server update requires --commit REVIEWED_COMMIT matching clean HEAD; no DEV override.' >&2; exit 1; }
        [[ $(git branch --show-current) == main ]] || { echo 'Use the reviewed main checkout.' >&2; exit 1; }
        sudo bash installer/server-preflight.sh
        ;;
    development|legacy)
        [[ $# == 0 && ${BLUECLOUDE_DEVELOPMENT_VM:-} == 1 ]] || { echo 'Legacy/development update requires explicit disposable DEV opt-in.' >&2; exit 1; }
        ;;
esac
installed=$(cat /etc/hosting-panel/phase0-installed)
case $installed in
    0.5.27) upgrade=1 ;;
    0.6.0) upgrade=1 ;;
    0.7.0) upgrade=0 ;;
    *) echo 'This updater supports 0.5.27/0.7.0 -> 0.7.0 or 0.7.0 development refresh.' >&2; exit 1 ;;
esac
[[ $(cat /etc/hosting-panel/port) != 8080 && $(cat /etc/hosting-panel/port) != 8444 && $(cat /etc/hosting-panel/port) != 8445 ]] || { echo "Panel port conflicts with reserved hosting ports 8080/8444/8445." >&2; exit 1; }
installed_commit=$(cat /opt/hosting-panel/current/build-manifest/git-commit 2>/dev/null || true)
rebuild=$upgrade
if [[ $commit != "$installed_commit" ]]; then rebuild=1; fi
work=$(mktemp -d)
# Preserve the deployment status even if a temporary-file cleanup fails.
cleanup_work(){
    if ! rm -rf -- "$work"; then
        printf '[update] WARNING: temporary files remain in %s; remove them after inspecting the path.\n' "$work" >&2
    fi
}
trap 'rc=$?; cleanup_work; exit "$rc"' EXIT
mkdir "$work/source"
git archive --format=tar "$commit" | tar -xf - -C "$work/source"
cd "$work/source"
if (( rebuild )); then
    printf '[update] Building committed source %s\n' "$commit"
    bash installer/build.sh
    # Do not stop hosting workers until both built artifacts match the deployment target.
    [[ $(build/panel-api --version) == 0.7.0 && $(build/panel-cli version) == 0.7.0 ]] || { echo 'Build release does not match v0.7.0; existing services left untouched.' >&2; exit 1; }
fi
# Quiesce every API worker before changing /opt/hosting-panel/current.
paused=()
restore_paused(){
    if [[ $(cat /etc/hosting-panel/phase0-installed) == "$installed" && $(readlink -f /opt/hosting-panel/current) == "/opt/hosting-panel/releases/$installed" ]] && systemctl is-active --quiet hosting-panel-api.service; then
        # Do not reopen old workers against a new API after failed provisioning.
        local active_commit
        active_commit=$(cat /opt/hosting-panel/current/build-manifest/git-commit 2>/dev/null || true)
        if [[ $active_commit == "$installed_commit" ]] || [[ $(cat /etc/hosting-panel/hosting-provision-commit 2>/dev/null || true) == "$active_commit" && -n $active_commit ]]; then
            if (( ${#paused[@]} )); then sudo systemctl start "${paused[@]}"; fi
        else
            echo '[update] New API retained; retry provisioning before reopening paused workers.' >&2
        fi
    fi
}
trap 'rc=$?; if (( rc )); then restore_paused || true; fi; cleanup_work; exit "$rc"' EXIT
for socket in bluecloude-root-recovery.timer bluecloude-limits-reconcile.timer bluecloude-backup.timer bluecloude-site-create.socket bluecloude-static-publish.socket bluecloude-mariadb.socket bluecloude-account.socket bluecloude-home-files.socket; do
    if systemctl is-active --quiet "$socket"; then
        paused+=("$socket")
        sudo systemctl stop "$socket"
    fi
done
if [[ -n $(systemctl list-units --type=service --state=running,activating 'bluecloude-site-create@*.service' 'bluecloude-static-publish@*.service' 'bluecloude-mariadb@*.service' 'bluecloude-account@*.service' 'bluecloude-home-files@*.service' 'bluecloude-root-recovery.service' 'bluecloude-limits-reconcile.service' 'bluecloude-backup.service' --no-legend --plain) ]]; then
    echo 'A hosting operation is in progress; retry after it completes.' >&2; exit 1
fi
# Preflight and upgrade only the exact old dynamic vhosts. This runs before
# deployment so a stale mapping cannot cause a half-activated panel release.
sudo python3 -I -B "$work/source/installer/managed-domain-request.py" --verify-all
sudo python3 -I -B "$work/source/installer/enable-account-php.py" --harden
if (( upgrade )); then
    # The existing root agent binary and contracts are deliberately retained.
    if ! sudo bash installer/deploy-management.sh "$work/source/build" "$commit" "$work/source/installer/systemd/hosting-panel-api.service"; then
        exit 1
    fi
elif (( rebuild )); then
    sudo bash installer/deploy-refresh.sh "$work/source/build" "$commit" "$work/source/installer/systemd/hosting-panel-api.service" "$installed_commit"
else
    sudo systemctl start hosting-panel-api.service
    echo '[update] Exact commit already deployed; reconciling hosting without rebuilding.'
fi
[[ $(cat /opt/hosting-panel/current/build-manifest/git-commit) == "$commit" ]] || { echo '[update] Deployed commit mismatch.' >&2; exit 1; }
if [[ $profile == legacy ]]; then
    sudo bash installer/deployment-profile.sh adopt-legacy-development
fi
sudo bash installer/provision-hosting.sh "$commit"
printf '\n[update] v0.7.0 active. Existing accounts retained. Open the existing SSH-forwarded HTTPS URL; run bluecloude doctor.\n'
