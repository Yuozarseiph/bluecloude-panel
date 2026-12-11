#!/usr/bin/env bash
# Explicit root-operator development utility. No panel/API invocation.
set -Eeuo pipefail
umask 022
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail 'Run with sudo as the server operator.'
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
source "$ROOT/panel-agent/drivers/nginx/preview-config.sh"
export LC_ALL=C
base=/etc/hosting-panel; configs=$base/preview-sites; docs=/var/lib/bluecloude-preview-sites; runtime=/run/bluecloude-preview-nginx; port=8080
service=bluecloude-preview-nginx.service; unit=/etc/systemd/system/$service; main=$base/preview-nginx.conf
exec 9>/run/lock/bluecloude-preview-sites.lock
flock -n 9 || fail 'Another preview operation is running.'
root_batch_guard=/var/lib/bluecloude-preview-sites/.root-batch-pending
[[ ! -e $root_batch_guard && ! -L $root_batch_guard ]] || fail 'Document-root recovery pending.'
root_dir(){ [[ -d $1 && ! -L $1 && $(stat -c '%u:%a' -- "$1") == 0:755 ]]; }
root_file(){ [[ -f $1 && ! -L $1 && $(stat -c '%u:%a:%h' -- "$1") == 0:644:1 ]]; }
ensure_dir(){ if [[ ! -e $1 && ! -L $1 ]]; then mkdir -m 0755 -- "$1"; fi; root_dir "$1" || fail "Unsafe directory: $1"; }
root_dir "$base" || fail 'Panel installation required.'
[[ -x /usr/sbin/nginx ]] || fail 'Install Ubuntu nginx package first; this utility does not install or change the default Nginx service.'
getent passwd www-data >/dev/null || fail 'Missing www-data service user.'
# Refuse to replace unknown files; retain separately managed Nginx unchanged.
install_identical(){ local source=$1 target=$2; if [[ -e $target || -L $target ]]; then root_file "$target" && cmp -s "$source" "$target" || fail "Unexpected existing file: $target"; else install -m 0644 -- "$source" "$target"; fi; }
case ${1:-} in
 setup)
    [[ $# == 1 ]] || fail 'Usage: preview-sites.sh setup'
    if ! systemctl is-active --quiet "$service"; then [[ -z $(ss -H -ltn "sport = :$port") ]] || fail 'Port 8080 is already occupied.'; fi
    ensure_dir "$configs"; ensure_dir "$docs"
    tmp=$(mktemp); trap 'rm -f -- "$tmp"' EXIT
    preview_main_config "$configs" "$runtime" "$port" > "$tmp"
    if [[ -f $main && ! -L $main ]] && root_file "$main" && cmp -s <(preview_main_config "$configs" "$runtime" "$port" "$base/preview-tls-conf") "$main"; then
        : # Keep the managed TLS include on repeated setup.
    else
        install_identical "$tmp" "$main"
    fi
    install_identical "$ROOT/installer/systemd/$service" "$unit"
    systemctl daemon-reload
    if ! systemctl enable --now "$service" ||
       ! preview_wait_loopback_listener "$port" 15 ||
       ! preview_wait_default_http "$port" 15 ||
       ! systemctl is-active --quiet "$service"; then
        preview_service_diagnostics "$service"
        fail 'Preview service did not become ready; see diagnostics above.'
    fi
    echo 'Local static preview active on 127.0.0.1:8080.'
    ;;
 create)
    [[ $# == 2 ]] || fail 'Usage: preview-sites.sh create demo.test'
    domain=$2; preview_domain_valid "$domain" || fail 'Use a lowercase .test domain with valid DNS labels.'
    root_file "$base/panel-domain" || fail 'Panel domain is not configured.'
    panel_domain=$(cat "$base/panel-domain")
    preview_domain_valid "$panel_domain" || fail 'Invalid panel domain configuration.'
    [[ $domain != "$panel_domain" && $domain != *."$panel_domain" ]] || fail 'Domain reserved for the management panel.'
    root_dir "$configs" && root_dir "$docs" && root_file "$main" && root_file "$unit" || fail 'Run setup first.'
    systemctl is-active --quiet "$service" || fail 'Preview service is not active.'
    # Native pending reservations also own the domain name even before a vhost exists.
    python3 - "$domain" <<'PYRESERVE' || fail 'Domain reserved or hosting database unavailable.'
import sqlite3,sys
with sqlite3.connect("file:/var/lib/hosting-panel/panel.sqlite3?mode=ro",uri=True) as db:
    if db.execute("SELECT 1 FROM hosting_managed_domains WHERE domain=?",(sys.argv[1],)).fetchone():
        raise SystemExit(1)
PYRESERVE
    conf=$configs/$domain.conf; site=$docs/$domain
    [[ ! -e $conf && ! -L $conf && ! -e $site && ! -L $site ]] || fail 'Domain or document root already exists; refusing overwrite.'
    shopt -s nullglob; entries=("$configs"/*.conf); (( ${#entries[@]} < 100 )) || fail 'Preview domain limit reached.'
    stage=$(mktemp -d "$configs/.stage.XXXXXXXX"); chmod 0700 "$stage"
    created_site=0; published=0; success=0
    cleanup(){ rc=$?; trap - EXIT; set +e; if (( !success )); then if (( published )); then rm -f -- "$conf"; systemctl reload "$service" || echo 'Reload after rollback failed; inspect preview service.' >&2; fi; if (( created_site )); then rm -f -- "$site/index.html"; rmdir -- "$site"; fi; fi; rm -rf -- "$stage"; exit "$rc"; }
    trap cleanup EXIT; trap 'exit 130' INT; trap 'exit 143' TERM
    preview_site_config "$domain" "$docs" "$port" > "$stage/site.conf"
    preview_site_html "$domain" > "$stage/index.html"
    mkdir -m 0755 -- "$site"; created_site=1
    install -m 0644 "$stage/index.html" "$site/index.html"
    mv -T -- "$stage/site.conf" "$conf"; published=1
    systemctl reload "$service"
    for i in {1..10}; do
       if curl --noproxy '*' -fsS --max-time 2 -H "Host: $domain" "http://127.0.0.1:$port/" -o "$stage/response" && cmp -s "$stage/index.html" "$stage/response"; then success=1; break; fi
       sleep 1
    done
    (( success )) || fail 'Nginx did not serve the expected page; creation rolled back.'
    printf 'Created %s; verified HTTP response. Document root: %s\n' "$domain" "$site"
    # The HTTP transaction has committed. TLS reconciliation uses the same lock.
    flock -u 9
    if [[ $(cat "$base/phase0-installed") == 0.6.0 ]]; then
        bash "$ROOT/installer/provision-preview-tls.sh" || fail 'HTTP site retained; retry update to provision its TLS certificate.'
    fi
    ;;
 *) fail 'Usage: preview-sites.sh setup | create demo.test' ;;
esac
