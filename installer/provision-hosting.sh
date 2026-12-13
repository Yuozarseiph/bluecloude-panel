#!/usr/bin/env bash
# Common ordered, retryable hosting setup for install and update.
set -Eeuo pipefail
umask 022
[[ $EUID == 0 && $# == 1 ]] || exit 1
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
release=/opt/hosting-panel/releases/0.7.0
commit=$1
lock=/etc/hosting-panel/.hosting-provision.lock
[[ -d /etc/hosting-panel && ! -L /etc/hosting-panel && $(stat -c "%u:%g:%a" /etc/hosting-panel) == 0:0:755 ]] || exit 1
if [[ ! -e $lock && ! -L $lock ]]; then (umask 077; set -o noclobber; : > "$lock") || exit 1; fi
[[ -f $lock && ! -L $lock && $(stat -c "%u:%g:%a:%h" "$lock") == 0:0:600:1 ]] || exit 1
exec 8<>"$lock"
flock -n 8 || { echo "Another hosting provisioning operation is running." >&2; exit 1; }
[[ $(readlink -f /opt/hosting-panel/current) == "$release" ]] || exit 1
if [[ -n $commit ]]; then
    [[ $commit =~ ^[0-9a-f]{40}$ && $(cat "$release/build-manifest/git-commit") == "$commit" ]] || { echo 'Provisioning source/build commit mismatch.' >&2; exit 1; }
fi
step(){
    local label=$1 rc; shift
    printf '\n[provision] %s\n' "$label"
    if "$@"; then printf '[provision] PASS: %s\n' "$label"; else
        rc=$?
        printf '[provision] FAIL: %s (exit %s). Existing panel/data retained.\n' "$label" "$rc" >&2
        if [[ $label == MariaDB ]] && grep -qi microsoft /proc/sys/kernel/osrelease; then
            echo 'WSL: check Windows port 3306 and mirrored networking ignoredPorts. Never stop or reconfigure the Windows database automatically.' >&2
        fi
        echo 'Run bluecloude doctor; retry with bluecloude update after resolving the reported issue.' >&2
        return "$rc"
    fi
}
step 'CLI command' bash "$ROOT/installer/install-cli-link.sh"
step 'Account registry' bash "$ROOT/installer/ensure-account-registry.sh"
step 'Management domain' bash "$ROOT/installer/provision-panel-domain.sh"
step 'Nginx' bash "$ROOT/installer/provision-nginx.sh"
step 'MariaDB' bash "$ROOT/installer/provision-mariadb.sh"
# PHP CLI extensions first, then the managed FPM package/runtime, then phpMyAdmin.
step 'PHP extensions' bash "$ROOT/installer/provision-php-extensions.sh"
step 'PHP-FPM' bash "$ROOT/installer/provision-php-preview.sh" setup
step 'phpMyAdmin' bash "$ROOT/installer/provision-phpmyadmin.sh"
step 'Hosting workers' bash "$ROOT/installer/install-site-worker.sh" "$release"
step 'Worker sockets' systemctl enable --now bluecloude-site-create.socket bluecloude-static-publish.socket bluecloude-mariadb.socket bluecloude-account.socket bluecloude-home-files.socket
step 'Timers' systemctl start bluecloude-limits-reconcile.timer bluecloude-backup.timer
# The marker is evidence of completed provisioning, not a way to suppress errors.
if [[ -n $commit ]]; then
    marker=$(mktemp /etc/hosting-panel/.hosting-provision-commit.XXXXXXXX)
    trap 'rm -f -- "$marker"' EXIT
    printf '%s\n' "$commit" > "$marker"
    chmod 0644 "$marker"
    mv -Tf -- "$marker" /etc/hosting-panel/hosting-provision-commit
    trap - EXIT
fi
printf '[provision] Hosting provisioning complete. Run bluecloude doctor. Development QA is separate and must not run on a server.\n'
