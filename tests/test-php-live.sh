#!/usr/bin/env bash
# Actual installed PHP-FPM, Unix UID, systemd cgroup limits and Nginx HTTP/TLS.
set -Eeuo pipefail
fail(){ printf 'FAIL: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail 'Run with sudo.'
[[ $# == 0 || ( $# == 1 && $1 == --require-peer ) ]] || fail 'Usage: test-php-live.sh [--require-peer]'
require_peer=${1:-}
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
source "$ROOT/panel-agent/drivers/nginx/preview-config.sh"
base=/etc/hosting-panel; registry=$base/preview-php-enabled
[[ $(cat "$base/phase0-installed") == 0.5.14 ]] || fail 'Expected v0.5.14.'
shopt -s nullglob
entries=("$registry"/*); (( ${#entries[@]} > 0 )) || fail 'No enabled PHP runtime; enable the local pilot before acceptance.'
[[ $require_peer != --require-peer || ${#entries[@]} -ge 2 ]] || fail 'Two independently enabled PHP sites are required.'
declare -A seen_uid=()
for f in "${entries[@]}"; do
    domain=${f##*/}; id=$(preview_php_registered "$domain" "$registry") || fail 'Unsafe runtime marker.'
    [[ -n $id ]] || fail 'Empty runtime marker.'
    unit=bluecloude-php-preview@$id.service; uid=$(id -u "$id"); gid=$(id -g "$id")
    [[ $uid != 0 && $gid != 0 && $(id -G "$id") == "$gid" ]] || fail 'Unexpected privileged identity.'
    [[ -z ${seen_uid[$uid]+x} ]] || fail 'Duplicate runtime UID.'
    seen_uid[$uid]=1
    systemctl is-active --quiet "$unit" && systemctl is-enabled --quiet "$unit" || fail "Inactive runtime: $domain"
    [[ $(systemctl show -p User --value "$unit") == "$id" ]] || fail 'Wrong service identity.'
    pid=$(systemctl show -p MainPID --value "$unit"); [[ $pid =~ ^[1-9][0-9]*$ ]]
    [[ $(awk '/^Uid:/ {print $3}' "/proc/$pid/status") == "$uid" ]] || fail 'Effective UID mismatch.'
    [[ $(awk '/^NoNewPrivs:/ {print $2}' "/proc/$pid/status") == 1 && $(awk '/^CapEff:/ {print $2}' "/proc/$pid/status") =~ ^0+$ ]] || fail 'Unexpected process privileges.'
    [[ $(readlink "/proc/$pid/ns/net") != "$(readlink /proc/1/ns/net)" ]] || fail 'Missing private network namespace.'
    cg=$(systemctl show -p ControlGroup --value "$unit"); [[ $cg == /* && $cg != / && $cg != *..* ]] || fail 'Invalid cgroup path.'
    cgroup=/sys/fs/cgroup$cg
    expected="/system.slice/system-bluecloude\x2dphp\x2dpreview.slice/$unit"
    [[ $cg == "$expected" ]] || fail "Unexpected managed cgroup layout: $cg"
    runuser -u hosting-panel-api -- test -r "$cgroup/cpu.stat" || fail 'API cannot read runtime counters.'
    [[ $(cat "$cgroup/memory.max") == 134217728 && $(cat "$cgroup/pids.max") == 8 ]] || fail 'Memory or task cap not enforced.'
    read -r quota period < "$cgroup/cpu.max"
    [[ $quota =~ ^[0-9]+$ && $period =~ ^[0-9]+$ ]] && (( 2 * quota == period )) || fail 'CPU cap not enforced.'
    [[ -S /run/$id/fpm.sock ]] || fail 'Missing socket.'
    runuser -u www-data -- test -w "/run/$id/fpm.sock" || fail 'Nginx socket access denied.'
    ! runuser -u nobody -- test -w "/run/$id/fpm.sock" || fail 'Unrelated user has FPM socket access.'
    ! runuser -u nobody -- test -r "/var/lib/bluecloude-php-preview/$id/runtime.php" || fail 'Unrelated user can read PHP code.'
    ! runuser -u "$id" -- test -r "$base/preview-tls/$domain/key.pem" || fail 'Runtime can read website private key.'
    for peer in "${entries[@]}"; do
        [[ $peer != "$f" ]] || continue
        peerid=$(preview_php_registered "${peer##*/}" "$registry") || fail 'Unsafe peer marker.'
        ! runuser -u "$id" -- test -r "/var/lib/bluecloude-php-preview/$peerid/runtime.php" || fail 'Cross-site code access.'
        ! runuser -u "$id" -- test -w "/run/$peerid/fpm.sock" || fail 'Cross-site socket access.'
    done
    for scheme in http https; do
        if [[ $scheme == http ]]; then port=8080; else port=8444; fi
        url="$scheme://$domain:$port"; opts=(--noproxy '*' --max-time 8 --resolve "$domain:$port:127.0.0.1")
        [[ $scheme != https ]] || opts+=(--cacert "$base/preview-tls/$domain/cert.pem")
        curl "${opts[@]}" -fsS "$url/runtime.php?ignored=1" | python3 -c 'import sys,json; r=json.load(sys.stdin); assert r["domain"]==sys.argv[1] and r["sapi"]=="fpm-fcgi" and r["runtime"].startswith("8.3.") and r["uid"]==int(sys.argv[2]) and r["panel_access"] is False and r["peer_access"] is False' "$domain" "$uid"
        [[ $(curl "${opts[@]}" -sS -X POST -o /dev/null -w '%{http_code}' "$url/runtime.php") == 403 ]] || fail 'PHP POST accepted.'
        [[ $(curl "${opts[@]}" -sS -o /dev/null -w '%{http_code}' "$url/secret.php") == 404 ]] || fail 'Unapproved PHP path accepted.'
    done
    printf 'PASS: %s actual PHP-FPM, non-root UID, private network, HTTP/HTTPS, socket/file access, CPU/RAM/task cgroup limits.\n' "$domain"
    systemctl show "$unit" -p CPUUsageNSec -p MemoryCurrent -p TasksCurrent
 done
if (( ${#entries[@]} == 1 )); then echo 'NOTE: only one configured PHP site; unrelated-UID tests ran, multi-runtime peer tests require a second explicitly enabled site.'; fi
if (( ${#entries[@]} >= 2 )); then echo 'PASS: multiple independent PHP runtimes and peer UID/socket isolation.'; fi
echo 'Live PHP preview acceptance passed (fixed operator code only).'
