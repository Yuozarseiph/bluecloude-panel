#!/usr/bin/env bash
# Run only from a root-approved committed installer. Install the fixed helper
# into the root-owned release, not the API-writable state or user checkout.
set -Eeuo pipefail
[[ $EUID == 0 && $# == 1 ]] || exit 1
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
release=$1
[[ $release == /opt/hosting-panel/releases/0.7.0 && -d $release && ! -L $release && $(stat -c '%u:%g' "$release") == 0:0 && $(readlink -f /opt/hosting-panel/current) == "$release" ]] || exit 1
bash "$ROOT/installer/ensure-account-registry.sh"
install -d -m 0755 "$release/hosting-tools/installer/systemd" "$release/hosting-tools/panel-agent/drivers/nginx"
for f in uninstall.sh operator-inventory.py ensure-account-registry.sh preview-sites.sh deployment-profile.sh provision-preview-tls.sh site-create-request.py static-publish-request.py provision-hosting-home.py stage-hosting-layout.py switch-hosting-root.py batch-hosting-roots.py manage-mariadb.py mariadb-request.py apply-account-limits.py reconcile-account-limits.py account-request.py enable-account-php.py managed-domain-request.py check-account-storage.py home-files-request.py manage-backups.py terminate-hosting-account.py; do
    install -m 0644 "$ROOT/installer/$f" "$release/hosting-tools/installer/$f"
done
install -m 0644 "$ROOT/installer/systemd/bluecloude-preview-nginx.service" "$release/hosting-tools/installer/systemd/bluecloude-preview-nginx.service"
install -m 0644 "$ROOT/panel-agent/drivers/nginx/preview-config.sh" "$release/hosting-tools/panel-agent/drivers/nginx/preview-config.sh"
backup=/var/lib/bluecloude-preview-sites/.bluecloude-backups
if [[ ! -e $backup && ! -L $backup ]]; then mkdir -m 0700 -- "$backup"; fi
[[ -d $backup && ! -L $backup && $(stat -c '%u:%g:%a' "$backup") == 0:0:700 ]] || { echo 'Unsafe static backup directory.' >&2; exit 1; }
acct_backup=/var/lib/bluecloude-backups
if [[ ! -e $acct_backup && ! -L $acct_backup ]]; then mkdir -m 0700 -- "$acct_backup"; fi
[[ -d $acct_backup && ! -L $acct_backup && $(stat -c '%u:%g:%a' "$acct_backup") == 0:0:700 ]] || { echo 'Unsafe account backup directory.' >&2; exit 1; }
for f in bluecloude-site-create.socket bluecloude-site-create@.service bluecloude-static-publish.socket bluecloude-static-publish@.service bluecloude-mariadb.socket bluecloude-mariadb@.service bluecloude-account.socket bluecloude-account@.service bluecloude-home-files.socket bluecloude-home-files@.service bluecloude-php-account@.service bluecloude-root-recovery.service bluecloude-root-recovery.timer bluecloude-limits-reconcile.service bluecloude-limits-reconcile.timer bluecloude-backup.service bluecloude-backup.timer; do
    target="/etc/systemd/system/$f"
    if [[ -e $target || -L $target ]]; then
        [[ -f $target && ! -L $target && $(stat -c '%u:%a:%h' "$target") == 0:644:1 ]] || { echo "Unexpected existing worker unit: $target" >&2; exit 1; }
        if cmp -s "$ROOT/installer/systemd/$f" "$target"; then
            continue
        fi
        if [[ $f == bluecloude-static-publish.socket ]] &&
            sed -e '/^# Allow a retiring worker /d' -e 's/^MaxConnections=17$/MaxConnections=1/' -e 's/^Backlog=17$/Backlog=2/' "$ROOT/installer/systemd/$f" | cmp -s - "$target"; then
            install -m 0644 "$ROOT/installer/systemd/$f" "$target"
        elif [[ $f == bluecloude-account@.service || $f == bluecloude-home-files@.service ]]; then
            install -m 0644 "$ROOT/installer/systemd/$f" "$target"
        else
            echo "Unexpected existing worker unit: $target" >&2
            exit 1
        fi
    else
        install -m 0644 "$ROOT/installer/systemd/$f" "$target"
    fi
done
install -m 0644 "$ROOT/installer/systemd/bluecloude-panel.tmpfiles" /etc/tmpfiles.d/bluecloude-panel.conf
systemd-tmpfiles --create /etc/tmpfiles.d/bluecloude-panel.conf
systemctl daemon-reload
# Started only after the whole update/install succeeds; its first run would take the hosting lock.
systemctl enable bluecloude-limits-reconcile.timer bluecloude-backup.timer
systemctl enable --now bluecloude-root-recovery.timer bluecloude-mariadb.socket bluecloude-account.socket bluecloude-home-files.socket
