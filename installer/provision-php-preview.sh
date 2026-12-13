#!/usr/bin/env bash
# Ubuntu 24.04 local PHP-FPM pilot. Operator-only; never invoked by the API worker.
set -Eeuo pipefail
umask 022
export LC_ALL=C
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail 'Run via the installer or as the root server operator.'
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
source "$ROOT/panel-agent/drivers/nginx/preview-config.sh"
source "$ROOT/panel-agent/drivers/php/preview-config.sh"
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 && -d /run/systemd/system ]] || fail 'Ubuntu 24.04 with systemd required.'
base=/etc/hosting-panel; configs=$base/preview-sites; docs=/var/lib/bluecloude-preview-sites
registry=$base/preview-php-enabled; initialized=$base/preview-php-initialized; phpconf=/etc/bluecloude-php-preview; phpdocs=/var/lib/bluecloude-php-preview
nginx=bluecloude-preview-nginx.service; template=bluecloude-php-preview@.service
[[ $(cat "$base/phase0-installed") == 0.7.0 && $(readlink -f /opt/hosting-panel/current) == /opt/hosting-panel/releases/0.7.0 ]] || fail 'Active v0.7.0 required.'
root_dir(){ [[ -d $1 && ! -L $1 && $(stat -c '%u:%g:%a' -- "$1") == 0:0:755 ]]; }
root_file(){ [[ -f $1 && ! -L $1 && $(stat -c '%u:%g:%a:%h' -- "$1") == 0:0:644:1 ]]; }
ensure_dir(){ if [[ ! -e $1 && ! -L $1 ]]; then mkdir -m 0755 -- "$1"; fi; root_dir "$1" || fail "Unsafe directory: $1"; }
for d in "$base" "$configs" "$docs" "$base/preview-tls-conf" "$base/preview-tls"; do root_dir "$d" || fail "Unsafe directory: $d"; done
root_file "$base/panel-domain" || fail 'Missing panel domain.'
panel=$(cat "$base/panel-domain"); preview_domain_valid "$panel" || fail 'Invalid panel domain.'
exec 9>/run/lock/bluecloude-preview-sites.lock
flock -n 9 || fail 'Another preview operation is running.'
root_batch_guard=/var/lib/bluecloude-preview-sites/.root-batch-pending
[[ ! -e $root_batch_guard && ! -L $root_batch_guard ]] || fail 'Document-root recovery pending.'
for d in "$registry" "$phpconf" "$phpdocs"; do ensure_dir "$d"; done
systemctl is-active --quiet "$nginx" || fail 'Nginx must be active.'
install_fpm(){
    [[ -f /sys/fs/cgroup/cgroup.controllers ]] || fail 'Unified cgroups v2 required.'
    for controller in cpu memory pids; do grep -qw "$controller" /sys/fs/cgroup/cgroup.controllers || fail "Missing cgroup controller: $controller"; done
    if [[ ! -x /usr/sbin/php-fpm8.3 ]]; then
        echo '[php] Installing Ubuntu PHP 8.3 FPM (distribution service will not be started).'
        local policy=/usr/sbin/policy-rc.d mask=/etc/systemd/system/php8.3-fpm.service marker=$base/preview-php-package-managed temp
        [[ ! -e $policy && ! -L $policy ]] || fail 'Existing host policy-rc.d; install php8.3-fpm under the existing policy, then retry.'
        if [[ -e $mask || -L $mask ]]; then
            [[ -L $mask && $(readlink "$mask") == /dev/null ]] && root_file "$marker" && [[ $(cat "$marker") == bluecloude-preview ]] || fail 'Unknown PHP-FPM unit override.'
        else
            [[ $(systemctl show -p LoadState --value php8.3-fpm.service) == not-found && ! -e /etc/php/8.3/fpm && ! -L /etc/php/8.3/fpm && ! -e $marker && ! -L $marker ]] || fail 'Existing PHP-FPM configuration; refusing to replace it.'
            (set -o noclobber; printf 'bluecloude-preview\n' > "$marker")
            if ! ln -s /dev/null "$mask"; then rm -f -- "$marker"; fail 'Could not reserve distribution unit mask.'; fi
            systemctl daemon-reload
        fi
        temp=$(mktemp /usr/sbin/.bluecloude-php-policy.XXXXXXXX)
        (
            trap 'rc=$?; if [[ -e $policy && $policy -ef $temp ]]; then rm -f -- "$policy"; fi; rm -f -- "$temp"; exit "$rc"' EXIT
            trap 'exit 130' INT; trap 'exit 143' TERM
            printf '#!/bin/sh\nexit 101\n' > "$temp"; chmod 0755 "$temp"
            ln "$temp" "$policy" || fail 'Host service policy appeared concurrently.'
            apt-get update
            DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends php8.3-fpm
            [[ -x /usr/sbin/php-fpm8.3 && $(readlink "$mask") == /dev/null ]] || fail 'PHP-FPM installation incomplete.'
            ! systemctl is-active --quiet php8.3-fpm.service || fail 'Unexpected distribution PHP-FPM activation.'
        )
    else
        echo '[php] Existing PHP 8.3 FPM found; distribution configuration unchanged.'
    fi
    local target=/etc/systemd/system/$template
    if [[ -e $target || -L $target ]]; then
        root_file "$target" && cmp -s "$ROOT/installer/systemd/$template" "$target" || fail 'Unknown PHP preview unit; refusing overwrite.'
    else
        install -m 0644 "$ROOT/installer/systemd/$template" "$target"
    fi
    systemctl daemon-reload
}
domain_is_site(){
    local d=$1
    preview_domain_valid "$d" && [[ $d != "$panel" && $d != *."$panel" ]] &&
    root_file "$configs/$d.conf" && root_file "$base/preview-tls-conf/$d.conf" && root_dir "$docs/$d" && root_file "$docs/$d/index.html" && root_file "$base/preview-tls/$d/cert.pem"
}
select_domain(){ domain_is_site "$1" || fail 'Choose an existing, non-reserved, verified local website.'; }
# Stage each replacement on the same filesystem as the managed config.
# The caller holds the shared hosting lock and retains both old vhosts.
replace_config(){
    local src=$1 dst=$2 tmp
    tmp=$(mktemp "$stage/.publish.XXXXXXXX") || return 1
    if ! install -m 0644 -- "$src" "$tmp" || ! mv -Tf -- "$tmp" "$dst"; then
        rm -f -- "$tmp"; return 1
    fi
}
mark_initialized(){
    if [[ -e $initialized || -L $initialized ]]; then
        root_file "$initialized" && [[ $(cat "$initialized") == php-preview-v1 ]] || fail 'Unsafe PHP initialization marker.'
    else
        (set -o noclobber; printf 'php-preview-v1\n' > "$initialized")
    fi
}
# Verify actual FPM response through Nginx on both protocols. A successful
# systemctl start alone is not evidence that the site can execute PHP.
verify_php(){
    local domain=$1 id=$2 uid service attempt result scheme url port
    uid=$(id -u "$id"); [[ $uid != 0 ]] || return 1
    service=bluecloude-php-preview@$id.service
    systemctl is-active --quiet "$service" || return 1
    for scheme in http https; do
        if [[ $scheme == http ]]; then port=8080; else port=8444; fi
        url="$scheme://$domain:$port/runtime.php"
        local -a opts=(--noproxy '*' -fsS --max-time 4 --resolve "$domain:$port:127.0.0.1")
        [[ $scheme != https ]] || opts+=(--cacert "$base/preview-tls/$domain/cert.pem")
        result=''
        for attempt in {1..15}; do
            if result=$(curl "${opts[@]}" "$url" 2>/dev/null) && python3 -c 'import json,sys; v=json.loads(sys.argv[1]); assert v["domain"]==sys.argv[2] and v["sapi"]=="fpm-fcgi" and v["runtime"].startswith("8.3.") and v["uid"]==int(sys.argv[3]) and v["panel_access"] is False and v["peer_access"] is False' "$result" "$domain" "$uid"; then break; fi
            (( attempt < 15 )) || return 1
            sleep 1
        done
    done
    printf '[php] Verified HTTP and TLS PHP-FPM for %s (dedicated UID %s).\n' "$domain" "$uid"
}
check_identity(){
    local id=$1 uid gid
    uid=$(id -u "$id") && gid=$(id -g "$id") && [[ $uid =~ ^[0-9]+$ && $uid != 0 && $gid != 0 && $(id -G "$id") == "$gid" ]] || return 1
    [[ $(getent passwd "$id" | cut -d: -f6-7) == /nonexistent:/usr/sbin/nologin && $(getent group "$id" | cut -d: -f3-4) == "$gid:" ]] || return 1
    [[ $(stat -c '%U:%G:%a' "$phpdocs/$id") == "root:$id:750" && ! -L $phpdocs/$id && -d $phpdocs/$id ]] || return 1
    [[ $(stat -c '%U:%G:%a:%h' "$phpdocs/$id/runtime.php") == "root:$id:640:1" && ! -L $phpdocs/$id/runtime.php && -f $phpdocs/$id/runtime.php ]] || return 1
}
# Exact templates are checked before changing an existing site. Rollback never
# removes the existing website, its certificate, or another site's account.
enable_domain(){ (
    set -Eeuo pipefail
    local domain=$1 id service existing http tls marker stage
    select_domain "$domain"
    id=$(preview_php_id "$domain"); service=bluecloude-php-preview@$id.service
    http=$configs/$domain.conf; tls=$base/preview-tls-conf/$domain.conf; marker=$registry/$domain
    existing=$(preview_php_registered "$domain" "$registry") || fail 'Unsafe runtime marker.'
    cmp -s <(preview_site_config "$domain" "$docs" 8080 "$existing") "$http" && cmp -s <(preview_tls_site_config "$domain" "$docs" 8444 "$base/preview-tls" "$existing") "$tls" || fail 'Unknown website configuration; refusing overwrite.'
    stage=$(mktemp -d "$base/.php-preview.XXXXXXXX"); chmod 0700 "$stage"
    cp -p "$http" "$stage/original-http"; cp -p "$tls" "$stage/original-tls"
    local made_user=0 made_conf=0 made_docs=0 changed=0 started=0
    cleanup(){
        local rc=$?; trap - EXIT; set +e
        if (( rc != 0 )); then
            echo "[php] Provisioning failed for $domain; restoring previous routing." >&2
            journalctl -u "$service" -n 30 --no-pager >&2 || true
            if (( changed )); then
                replace_config "$stage/original-http" "$http"; replace_config "$stage/original-tls" "$tls"
                [[ -n $existing ]] || rm -f -- "$marker"
                systemctl reload "$nginx" || echo 'Nginx rollback reload failed; inspect before retrying.' >&2
            fi
            if (( started )) && [[ -z $existing ]]; then systemctl disable --now "$service" || true; fi
            # Only remove files/account created in this attempt. If the service
            # still runs after a failed stop, retain all artifacts for review.
            if ! systemctl is-active --quiet "$service"; then
                if (( made_docs )); then rm -f -- "$phpdocs/$id/runtime.php"; rmdir -- "$phpdocs/$id"; fi
                if (( made_conf )); then rm -f -- "$phpconf/$id/domain" "$phpconf/$id/fpm.conf"; rmdir -- "$phpconf/$id"; fi
                if (( made_user )); then if userdel "$id" && getent group "$id" >/dev/null; then groupdel "$id" || true; fi; fi
            fi
        fi
        rm -rf -- "$stage"; exit "$rc"
    }
    trap cleanup EXIT; trap 'exit 130' INT; trap 'exit 143' TERM
    if [[ ! -e $phpconf/$id && ! -L $phpconf/$id ]]; then
        [[ -z $existing && ! -e $phpdocs/$id && ! -L $phpdocs/$id ]] && ! getent passwd "$id" >/dev/null && ! getent group "$id" >/dev/null || fail 'Runtime identity or path collision.'
        useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$id"; made_user=1
        mkdir -m 0755 "$phpconf/$id"; made_conf=1
        printf '%s\n' "$domain" > "$phpconf/$id/domain"
        php_preview_fpm_config "$id" > "$phpconf/$id/fpm.conf"
        mkdir -m 0750 "$phpdocs/$id"; made_docs=1
        chown "root:$id" "$phpdocs/$id"
        php_preview_code "$domain" > "$stage/runtime.php"
        install -o root -g "$id" -m 0640 "$stage/runtime.php" "$phpdocs/$id/runtime.php"
    fi
    root_dir "$phpconf/$id" && root_file "$phpconf/$id/domain" && root_file "$phpconf/$id/fpm.conf" && [[ $(cat "$phpconf/$id/domain") == "$domain" ]] && cmp -s <(php_preview_fpm_config "$id") "$phpconf/$id/fpm.conf" && check_identity "$id" && cmp -s <(php_preview_code "$domain") "$phpdocs/$id/runtime.php" || fail 'Existing runtime artifacts differ from managed templates.'
    started=1
    systemctl enable --now "$service"
    for attempt in {1..15}; do
        [[ -S /run/$id/fpm.sock ]] && runuser -u www-data -- test -w "/run/$id/fpm.sock" && break
        (( attempt < 15 )) || fail 'PHP-FPM socket is unavailable to Nginx.'
        sleep 1
    done
    if [[ -z $existing ]]; then
        preview_site_config "$domain" "$docs" 8080 "$id" > "$stage/http"
        preview_tls_site_config "$domain" "$docs" 8444 "$base/preview-tls" "$id" > "$stage/tls"
        printf '%s\n' "$id" > "$stage/marker"
        changed=1
        replace_config "$stage/http" "$http"; replace_config "$stage/tls" "$tls"; replace_config "$stage/marker" "$marker"
        systemctl reload "$nginx"
    fi
    verify_php "$domain" "$id" || fail 'Actual PHP-FPM HTTP/HTTPS verification failed.'
); }
# Remove only the fixed route and stop the managed runtime. Code and account
# remain intact for explicit re-enable; existing static site is unaffected.
disable_domain(){ (
    set -Eeuo pipefail
    local domain=$1 id service http tls marker stage changed=0
    select_domain "$domain"
    id=$(preview_php_registered "$domain" "$registry") || fail 'Unsafe runtime marker.'
    [[ -n $id ]] || { echo '[php] No PHP route configured.'; return 0; }
    service=bluecloude-php-preview@$id.service; http=$configs/$domain.conf; tls=$base/preview-tls-conf/$domain.conf; marker=$registry/$domain
    cmp -s <(preview_site_config "$domain" "$docs" 8080 "$id") "$http" && cmp -s <(preview_tls_site_config "$domain" "$docs" 8444 "$base/preview-tls" "$id") "$tls" || fail 'Unknown website configuration.'
    stage=$(mktemp -d "$base/.php-disable.XXXXXXXX"); chmod 0700 "$stage"
    cp -p "$http" "$stage/http"; cp -p "$tls" "$stage/tls"; cp -p "$marker" "$stage/marker"
    cleanup(){ local rc=$?; trap - EXIT; set +e; if (( rc != 0 && changed )); then replace_config "$stage/http" "$http"; replace_config "$stage/tls" "$tls"; replace_config "$stage/marker" "$marker"; systemctl enable --now "$service"; systemctl reload "$nginx"; fi; rm -rf -- "$stage"; exit "$rc"; }
    trap cleanup EXIT; trap 'exit 130' INT; trap 'exit 143' TERM
    changed=1
    preview_site_config "$domain" "$docs" 8080 > "$stage/static-http"; preview_tls_site_config "$domain" "$docs" 8444 "$base/preview-tls" > "$stage/static-tls"
    replace_config "$stage/static-http" "$http"; replace_config "$stage/static-tls" "$tls"; rm -f -- "$marker"
    systemctl reload "$nginx"
    local attempt code
    for attempt in {1..15}; do
        code=$(curl --noproxy '*' -sS --max-time 4 -o /dev/null -w '%{http_code}' --cacert "$base/preview-tls/$domain/cert.pem" --resolve "$domain:8444:127.0.0.1" "https://$domain:8444/runtime.php")
        [[ $code != 404 ]] || break
        (( attempt < 15 )) || fail 'Static route restoration not verified.'
        sleep 1
    done
    systemctl disable --now "$service"
    printf '[php] Disabled PHP preview for %s; static website and runtime files retained.\n' "$domain"
); }
shopt -s nullglob
case ${1:-} in
 setup)
    [[ $# == 1 ]] || fail 'Usage: provision-php-preview.sh setup'
    install_fpm
    source "$ROOT/installer/deployment-profile.sh"
    profile=$(bluecloude_profile)
    entries=("$registry"/*)
    if (( ${#entries[@]} )); then
        for f in "${entries[@]}"; do enable_domain "${f##*/}"; done
    elif [[ -e $initialized || -L $initialized ]]; then
        mark_initialized
        echo '[php] All PHP previews are disabled; retaining operator choice.'
    elif [[ $profile == server ]]; then
        echo '[php] Server profile: native account runtimes are provisioned on demand; no demonstration runtime.'
    else
        sites=("$configs"/*.conf); (( ${#sites[@]} )) || fail 'No configured static website.'
        preferred=${panel#*.}; default=${sites[0]##*/}; default=${default%.conf}
        if [[ -f $configs/$preferred.conf ]]; then default=$preferred; fi
        domain=$default
        if [[ -t 0 ]]; then
            printf 'Existing local websites:\n'; printf '  %s\n' "${sites[@]##*/}" | sed 's/\.conf$//'
            while true; do
                printf 'PHP preview website [%s]: ' "$default"
                IFS= read -r domain || fail 'PHP setup cancelled.'
                domain=${domain:-$default}
                domain_is_site "$domain" && break
                echo 'Choose an existing, non-reserved local website.' >&2
            done
        fi
        enable_domain "$domain"
    fi
    mark_initialized
    ;;
 enable) [[ $# == 2 ]] || fail 'Usage: provision-php-preview.sh enable DOMAIN'; install_fpm; enable_domain "$2"; mark_initialized;;
 disable) [[ $# == 2 ]] || fail 'Usage: provision-php-preview.sh disable DOMAIN'; disable_domain "$2";;
 status)
    [[ $# == 1 ]] || fail 'Usage: provision-php-preview.sh status'
    for f in "$registry"/*; do
        domain=${f##*/}; id=$(preview_php_registered "$domain" "$registry") || fail 'Unsafe runtime marker.'
        printf '\n[php] %s\n' "$domain"
        systemctl show "bluecloude-php-preview@$id.service" -p ActiveState -p User -p CPUUsageNSec -p CPUQuotaPerSecUSec -p MemoryCurrent -p MemoryMax -p TasksCurrent -p TasksMax
    done
    ;;
 *) fail 'Usage: provision-php-preview.sh setup | enable DOMAIN | disable DOMAIN | status';;
esac
