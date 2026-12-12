#!/usr/bin/env bash
# BlueCloude Panel safe, idempotent uninstaller.
# Modes:
#   --dry-run                              Show verified panel inventory; change nothing.
#   --keep-data                            Stop/remove panel units and binaries; keep SQLite, homes, sites, DBs.
#   --purge --confirm-hostname <hostname>  Remove all verified BlueCloude units, configs, SQLite, homes, sites,
#                                          runtimes, mounts, users, and panel-owned MariaDB schemas/users.
# Never deletes SSH, networking, Hyper-V, operator Linux accounts, Git checkouts, /home, or /var/lib/mysql.
set -Eeuo pipefail
umask 022
export LC_ALL=C

fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail 'Run as root (with sudo).'

MODE=''
CONFIRM_HOST=''
while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run) MODE=dry-run; shift ;;
        --keep-data) MODE=keep-data; shift ;;
        --purge) MODE=purge; shift ;;
        --confirm-hostname)
            [[ $# -ge 2 ]] || fail '--confirm-hostname requires a value.'
            CONFIRM_HOST=$2; shift 2 ;;
        *) fail "Unknown option: $1" ;;
    esac
done
[[ -n $MODE ]] || fail 'Specify one of: --dry-run, --keep-data, or --purge --confirm-hostname <hostname>.'
ACTUAL_HOST=$(hostname)
if [[ $MODE == purge ]]; then
    [[ $CONFIRM_HOST == "$ACTUAL_HOST" ]] || fail "Purge requires --confirm-hostname '$ACTUAL_HOST' (got: '$CONFIRM_HOST')."
fi

# Refuse removal while an interrupted document-root batch recovery is pending.
if [[ -e /var/lib/bluecloude-preview-sites/.root-batch-pending || -L /var/lib/bluecloude-preview-sites/.root-batch-pending ]]; then
    fail 'Unresolved document-root batch recovery (.root-batch-pending) detected; resolve recovery before uninstall.'
fi

exec 9>/run/lock/hosting-panel-install.lock
flock -n 9 || fail 'Another installer or uninstaller is running.'

CORE_UNITS=(
    hosting-panel-api.service
    hosting-panel-agent.socket
    hosting-panel-agent.service
    bluecloude-site-create.socket
    bluecloude-static-publish.socket
    bluecloude-mariadb.socket
    bluecloude-account.socket
    bluecloude-home-files.socket
    bluecloude-root-recovery.timer
    bluecloude-root-recovery.service
    bluecloude-limits-reconcile.timer
    bluecloude-limits-reconcile.service
    bluecloude-backup.timer
    bluecloude-backup.service
    bluecloude-phpmyadmin.service
    bluecloude-preview-nginx.service
)
TEMPLATE_UNITS=(
    bluecloude-site-create@.service
    bluecloude-static-publish@.service
    bluecloude-mariadb@.service
    bluecloude-account@.service
    bluecloude-home-files@.service
    bluecloude-php-account@.service
    bluecloude-php-preview@.service
)
MANAGED_PATHS_BIN=(/opt/hosting-panel /run/hosting-panel)
MANAGED_PATHS_DATA=(
    /etc/hosting-panel
    /var/lib/hosting-panel
    /var/lib/hosting-panel-homes
    /var/lib/bluecloude-preview-sites
    /var/lib/bluecloude-php-preview
    /etc/bluecloude-php-preview
    /etc/bluecloude-php-accounts
    /run/bluecloude-preview-nginx
)
MARIADB_DROPIN=/etc/mysql/mariadb.conf.d/99-bluecloude-loopback.cnf

collect_php_instances(){
    systemctl list-units --all --type=service --no-legend --plain 'bluecloude-php-preview@bcphp-*.service' 'bluecloude-php-account@bcacct-*.service' 2>/dev/null | awk '{print $1}' | grep -E '^bluecloude-php-(preview@bcphp-[0-9a-f]{20}|account@bcacct-[0-9]+)\.service$' || true
}
collect_acct_slices(){
    find /etc/systemd/system -maxdepth 1 -type f -name 'bluecloude-acct-*.slice' -printf '%f\n' 2>/dev/null | grep -E '^bluecloude-acct-[0-9]+\.slice$' || true
}
collect_managed_users(){
    getent passwd | awk -F: '$1=="hosting-panel-api" || $1=="hosting-panel-build" || $1 ~ /^bcacct-[0-9]+$/ || $1 ~ /^bcphp-[0-9a-f]{20}$/ {print $1}'
}
collect_managed_homes(){
    find /home -maxdepth 1 -mindepth 1 -type d -name 'bcacct-*' 2>/dev/null | grep -E '^/home/bcacct-[0-9]+$' || true
}
collect_managed_mounts(){
    findmnt -rn -o TARGET 2>/dev/null | grep -E '^(/var/lib/bluecloude-preview-sites/|/home/bcacct-[0-9]+)' | sort -r || true
}
collect_managed_dbs(){
    if systemctl is-active --quiet mariadb.service 2>/dev/null && command -v mariadb >/dev/null 2>&1; then
        mariadb --batch --skip-column-names -e "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME REGEXP '^bc_[0-9]+_[a-z0-9_]+$';" 2>/dev/null || true
    fi
}
collect_managed_db_users(){
    if systemctl is-active --quiet mariadb.service 2>/dev/null && command -v mariadb >/dev/null 2>&1; then
        mariadb --batch --skip-column-names -e "SELECT CONCAT(User, '@', Host) FROM mysql.user WHERE User REGEXP '^bc_[0-9]+_[a-z0-9_]+$' AND Host IN ('localhost','127.0.0.1');" 2>/dev/null || true
    fi
}

safe_rm_dir_or_file(){
    local p=$1
    [[ $p == /* && $p != / && $p != /home && $p != /var && $p != /var/lib && $p != /etc && $p != /opt && $p != /run ]] || fail "Refusing unsafe path: $p"
    if [[ -L $p ]]; then
        fail "Refusing to remove symlink at managed path: $p"
    fi
    if [[ -e $p ]]; then
        rm -rf -- "$p"
    fi
}

printf '[uninstall] Host: %s | Mode: %s\n' "$ACTUAL_HOST" "$MODE"
printf '[uninstall] Active PHP instances: %s\n' "$(collect_php_instances | tr '\n' ' ')"
printf '[uninstall] Account slices: %s\n' "$(collect_acct_slices | tr '\n' ' ')"
printf '[uninstall] Managed Linux users: %s\n' "$(collect_managed_users | tr '\n' ' ')"
printf '[uninstall] Managed /home/bcacct-* dirs: %s\n' "$(collect_managed_homes | tr '\n' ' ')"
printf '[uninstall] Managed mounts: %s\n' "$(collect_managed_mounts | tr '\n' ' ')"
printf '[uninstall] Managed MariaDB schemas: %s\n' "$(collect_managed_dbs | tr '\n' ' ')"
printf '[uninstall] Managed MariaDB users: %s\n' "$(collect_managed_db_users | tr '\n' ' ')"

if [[ $MODE == dry-run ]]; then
    echo '[uninstall] Dry-run complete. No changes were made.'
    exit 0
fi

# Remove only the exact installed CLI link, never another operator command.
if [[ -L /usr/local/bin/bluecloude && $(readlink /usr/local/bin/bluecloude) == /opt/hosting-panel/current/bin/panel-cli ]]; then
    rm -- /usr/local/bin/bluecloude
fi

# 1. Stop and disable core services, sockets, timers, and per-site PHP instances.
for u in "${CORE_UNITS[@]}"; do
    systemctl stop "$u" 2>/dev/null || true
    systemctl disable "$u" 2>/dev/null || true
done
while IFS= read -r svc; do
    [[ -n $svc ]] || continue
    systemctl stop "$svc" 2>/dev/null || true
    systemctl disable "$svc" 2>/dev/null || true
done < <(collect_php_instances)

# 2. Remove systemd unit files and drop-ins owned by BlueCloude.
for u in "${CORE_UNITS[@]}" "${TEMPLATE_UNITS[@]}"; do
    rm -f -- "/etc/systemd/system/$u"
done
for dropin in \
    /etc/systemd/system/bluecloude-php-preview@bcphp-*.service.d/10-account-slice.conf \
    /etc/systemd/system/bluecloude-php-account@bcacct-*.service.d/10-account-slice.conf \
    /etc/systemd/system/bluecloude-preview-nginx.service.d/60-home-bcacct-*.conf \
    /etc/systemd/system/bluecloude-static-publish@.service.d/60-home-bcacct-*.conf; do
    [[ -f $dropin && ! -L $dropin ]] || continue
    rm -f -- "$dropin"
    rmdir --ignore-fail-on-non-empty "$(dirname "$dropin")" 2>/dev/null || true
done
while IFS= read -r sl; do
    [[ -n $sl ]] || continue
    systemctl stop "$sl" 2>/dev/null || true
    rm -f -- "/etc/systemd/system/$sl"
done < <(collect_acct_slices)
# Remove distribution PHP-FPM mask only if created by BlueCloude.
if [[ -f /etc/hosting-panel/preview-php-package-managed && $(cat /etc/hosting-panel/preview-php-package-managed 2>/dev/null) == bluecloude-preview ]]; then
    if [[ -L /etc/systemd/system/php8.3-fpm.service && $(readlink /etc/systemd/system/php8.3-fpm.service) == /dev/null ]]; then
        rm -f -- /etc/systemd/system/php8.3-fpm.service
    fi
fi

# 3. Always remove panel binaries/runtime sockets.
for p in "${MANAGED_PATHS_BIN[@]}"; do
    safe_rm_dir_or_file "$p"
done

if [[ $MODE == keep-data ]]; then
    systemctl daemon-reload
    systemctl reset-failed 2>/dev/null || true
    echo '[uninstall] Panel binaries and systemd units removed. Data, homes, configs, and MariaDB databases preserved.'
    exit 0
fi

# 4. Purge mode: drop ONLY verified BlueCloude MariaDB schemas & SQL users.
if systemctl is-active --quiet mariadb.service 2>/dev/null && command -v mariadb >/dev/null 2>&1; then
    while IFS= read -r userhost; do
        [[ -n $userhost ]] || continue
        u_part=${userhost%@*}
        h_part=${userhost#*@}
        [[ $u_part =~ ^bc_[0-9]+_[a-z0-9_]+$ && ($h_part == localhost || $h_part == 127.0.0.1) ]] || fail "Refusing unexpected DB user: $userhost"
        mariadb --batch -e "DROP USER IF EXISTS '${u_part}'@'${h_part}';"
    done < <(collect_managed_db_users)
    while IFS= read -r schema; do
        [[ -n $schema ]] || continue
        [[ $schema =~ ^bc_[0-9]+_[a-z0-9_]+$ ]] || fail "Refusing unexpected DB schema: $schema"
        mariadb --batch -e "DROP DATABASE IF EXISTS \`${schema}\`;"
    done < <(collect_managed_dbs)
    mariadb --batch -e "FLUSH PRIVILEGES;"
fi
if [[ -f $MARIADB_DROPIN && ! -L $MARIADB_DROPIN ]]; then
    rm -f -- "$MARIADB_DROPIN"
fi

# 5. Unmount verified BlueCloude bind mounts (deepest first).
while IFS= read -r mnt; do
    [[ -n $mnt ]] || continue
    umount "$mnt" || fail "Could not unmount $mnt"
done < <(collect_managed_mounts)

# 6. Remove verified managed /home/bcacct-* directories and data paths.
while IFS= read -r hdir; do
    [[ -n $hdir ]] || continue
    safe_rm_dir_or_file "$hdir"
done < <(collect_managed_homes)
for p in "${MANAGED_PATHS_DATA[@]}"; do
    safe_rm_dir_or_file "$p"
done

# 7. Remove verified panel Linux users & groups.
while IFS= read -r usr; do
    [[ -n $usr ]] || continue
    pkill -KILL -u "$usr" 2>/dev/null || true
    userdel "$usr" 2>/dev/null || true
    if getent group "$usr" >/dev/null; then
        groupdel "$usr" 2>/dev/null || true
    fi
done < <(collect_managed_users)

# Remove residual lock files and tmpfiles config owned by BlueCloude.
rm -f -- /run/lock/bluecloude-preview-sites.lock /etc/tmpfiles.d/bluecloude-panel.conf

systemctl daemon-reload
systemctl reset-failed 2>/dev/null || true
echo '[uninstall] Purge complete. SSH, networking, operator account, Git repo, and host backups preserved.'
