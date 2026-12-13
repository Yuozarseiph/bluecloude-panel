#!/usr/bin/env bash
# Automatically reconcile per-domain local TLS without changing panel TLS.
set -Eeuo pipefail
umask 022
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 && $# == 0 ]] || fail 'Use the hosting provisioner as root.'
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
source "$ROOT/panel-agent/drivers/nginx/preview-config.sh"
base=/etc/hosting-panel; configs=$base/preview-sites; docs=/var/lib/bluecloude-preview-sites; runtime=/run/bluecloude-preview-nginx
main=$base/preview-nginx.conf; tlsconf=$base/preview-tls-conf; certs=$base/preview-tls; service=bluecloude-preview-nginx.service
exec 9>/run/lock/bluecloude-preview-sites.lock
flock -n 9 || fail 'Another preview operation is running.'
root_batch_guard=/var/lib/bluecloude-preview-sites/.root-batch-pending
[[ ! -e $root_batch_guard && ! -L $root_batch_guard ]] || fail 'Document-root recovery pending.'
root_dir(){ [[ -d $1 && ! -L $1 && $(stat -c '%u:%a' -- "$1") == 0:755 ]]; }
root_file(){ [[ -f $1 && ! -L $1 && $(stat -c '%u:%a:%h' -- "$1") == 0:644:1 ]]; }
for d in "$base" "$configs" "$docs"; do root_dir "$d" || fail "Unsafe directory: $d"; done
root_file "$main" || fail 'Unsafe Nginx configuration.'
[[ $(cat "$base/phase0-installed") == 0.7.0 && $(cat "$base/port") != 8444 ]] || fail 'Expected v0.7.0 and free HTTPS preview port.'
systemctl is-active --quiet "$service" || fail 'HTTP preview must be active.'
if cmp -s <(preview_main_config "$configs" "$runtime" 8080) "$main"; then
    [[ -z $(ss -H -ltn 'sport = :8444') ]] || fail 'Port 8444 already occupied; no existing listener will be changed.'
elif ! cmp -s <(preview_main_config "$configs" "$runtime" 8080 "$tlsconf") "$main"; then
    fail 'Unknown preview configuration; refusing to replace it.'
fi
for d in "$tlsconf" "$certs"; do if [[ ! -e $d && ! -L $d ]]; then mkdir -m 0755 "$d"; fi; root_dir "$d" || fail "Unsafe directory: $d"; done
stage=$(mktemp -d "$base/.preview-tls.XXXXXXXX"); chmod 0700 "$stage"
cp -p "$main" "$stage/original.conf"
created=(); migrated=(); changed=0
cleanup(){
    rc=$?; trap - EXIT; set +e
    if (( rc != 0 )); then
        for f in "${created[@]}"; do rm -f -- "$f"; done
        for f in "${migrated[@]}"; do
            if [[ $f == "$configs/"* ]]; then prefix=http; else prefix=tls; fi
            install -m 0644 "$stage/$prefix-${f##*/}" "$f" || echo "Config restore failed: $f" >&2
        done
        if (( changed )); then
            install -m 0644 "$stage/original.conf" "$stage/restore.conf" && mv -Tf "$stage/restore.conf" "$main" && systemctl reload "$service" || echo 'TLS rollback reload failed; inspect preview service.' >&2
        fi
        echo 'TLS provisioning incomplete; HTTP site files and generated certificates retained for retry.' >&2
    fi
    rm -rf -- "$stage"; exit "$rc"
}
trap cleanup EXIT; trap 'exit 130' INT; trap 'exit 143' TERM
migrate_config(){
    local src=$1 target=$2 old=$3 prefix=$4
    root_file "$target" || fail "Unsafe config: $target"
    if cmp -s "$src" "$target"; then return; fi
    cmp -s "$old" "$target" || fail "Unknown config: $target"
    cp -p "$target" "$stage/$prefix-${target##*/}"
    migrated+=("$target"); changed=1
    install -m 0644 "$src" "$stage/replacement.conf"
    mv -Tf "$stage/replacement.conf" "$target"
}
publish_config(){
    local src=$1 target=$2
    if [[ -e $target || -L $target ]]; then root_file "$target" && cmp -s "$src" "$target" || fail "Unexpected TLS configuration: $target"; else install -m 0644 "$src" "$target"; created+=("$target"); fi
}
shopt -s nullglob
source "$ROOT/installer/deployment-profile.sh"
profile=$(bluecloude_profile)
entries=("$configs"/*.conf)
(( ${#entries[@]} <= 100 )) || fail 'Expected at most 100 configured preview sites.'
[[ $profile == server || ${#entries[@]} -gt 0 ]] || fail 'Development profile requires an initial preview site.'
# Validate the complete inventory before publishing any TLS configurations.
for f in "${entries[@]}"; do
    domain=${f##*/}; domain=${domain%.conf}; preview_domain_valid "$domain" || fail 'Invalid inventory domain.'
    php_id=$(preview_php_registered "$domain" "$base/preview-php-enabled") || fail "Unsafe PHP runtime marker: $domain"
    root_file "$f" || fail "Unsafe site configuration: $f"
    kind=$(python3 -I -B "$ROOT/installer/managed-domain-request.py" --inspect "$domain") || fail "Unsafe native domain configuration: $domain"
    if [[ $kind != managed ]]; then
        kind=$(python3 -I -B "$ROOT/installer/enable-account-php.py" --inspect "$domain") || fail "Unsafe dynamic site configuration: $domain"
    fi
    if [[ $kind == dynamic || $kind == managed ]]; then
        continue
    fi
    preview_site_config "$domain" "$docs" 8080 "$php_id" > "$stage/http-new"
    preview_site_config "$domain" "$docs" 8080 "$php_id" legacy > "$stage/http-old"
    document_root=$(preview_document_root "$domain" "$docs") || fail "Invalid active root: $domain"
    root_dir "$document_root" && root_file "$document_root/index.html" || fail "Unsafe preview content: $domain"
    # Old vhosts served only index.html. Do not silently expose files an
    # operator may have placed in that root outside the managed pilot.
    if ! cmp -s "$stage/http-new" "$f"; then
        [[ -z $(find "$document_root" -mindepth 1 -maxdepth 1 ! -name index.html -print -quit) ]] || fail "Legacy site has unmanaged files; review before enabling asset routes: $domain"
    fi
    migrate_config "$stage/http-new" "$f" "$stage/http-old" http
done
for f in "$tlsconf"/*.conf; do
    name=${f##*/}; [[ $name == 00-default.conf || -f $configs/$name ]] || fail "Unexpected TLS config: $f"
done
preview_tls_default_config 8444 > "$stage/default.conf"
publish_config "$stage/default.conf" "$tlsconf/00-default.conf"
for f in "${entries[@]}"; do
    domain=${f##*/}; domain=${domain%.conf}; dest=$certs/$domain
    if [[ ! -e $dest && ! -L $dest ]]; then
        mkdir -m 0700 "$stage/certificate"
        openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 365 -subj '/CN=BlueCloude local preview' -addext "subjectAltName=DNS:$domain" -addext 'basicConstraints=critical,CA:FALSE' -addext 'extendedKeyUsage=serverAuth' -keyout "$stage/certificate/key.pem" -out "$stage/certificate/cert.pem" 2>"$stage/openssl.log" || { cat "$stage/openssl.log" >&2; fail 'Certificate generation failed.'; }
        chown root:www-data "$stage/certificate" "$stage/certificate/key.pem"; chmod 0750 "$stage/certificate"; chmod 0640 "$stage/certificate/key.pem"; chmod 0644 "$stage/certificate/cert.pem"
        mv -T "$stage/certificate" "$dest"
        printf '[hosting] Created local TLS certificate for %s\n' "$domain"
    fi
    [[ -d $dest && ! -L $dest && $(stat -c '%U:%G:%a' "$dest") == root:www-data:750 ]] || fail "Unsafe certificate directory: $dest"
    root_file "$dest/cert.pem" || fail 'Unsafe public certificate.'
    [[ -f $dest/key.pem && ! -L $dest/key.pem && $(stat -c '%U:%G:%a:%h' "$dest/key.pem") == root:www-data:640:1 ]] || fail 'Unsafe private key.'
    openssl verify -CAfile "$dest/cert.pem" -purpose sslserver -verify_hostname "$domain" "$dest/cert.pem" >/dev/null || fail "Invalid or expired local certificate for $domain; inspect before renewal."
    cmp -s <(openssl x509 -in "$dest/cert.pem" -pubkey -noout) <(openssl pkey -in "$dest/key.pem" -pubout) || fail 'Certificate and key mismatch.'
    kind=$(python3 -I -B "$ROOT/installer/managed-domain-request.py" --inspect "$domain") || fail "Unsafe native domain configuration: $domain"
    if [[ $kind != managed ]]; then
        kind=$(python3 -I -B "$ROOT/installer/enable-account-php.py" --inspect "$domain") || fail "Unsafe dynamic site configuration: $domain"
    fi
    if [[ $kind == dynamic || $kind == managed ]]; then
        # The exact TLS vhost pair was validated above; certificate and key
        # are still validated, but never regenerate a dynamic vhost as static.
        continue
    fi
    php_id=$(preview_php_registered "$domain" "$base/preview-php-enabled") || fail "Unsafe PHP runtime marker: $domain"
    preview_tls_site_config "$domain" "$docs" 8444 "$certs" "$php_id" > "$stage/site.conf"
    if [[ -e $tlsconf/$domain.conf || -L $tlsconf/$domain.conf ]]; then
        preview_tls_site_config "$domain" "$docs" 8444 "$certs" "$php_id" legacy > "$stage/tls-old"
        migrate_config "$stage/site.conf" "$tlsconf/$domain.conf" "$stage/tls-old" tls
    else
        publish_config "$stage/site.conf" "$tlsconf/$domain.conf"
    fi
done
preview_main_config "$configs" "$runtime" 8080 "$tlsconf" > "$stage/new.conf"
if ! cmp -s "$stage/new.conf" "$main"; then changed=1; mv -Tf "$stage/new.conf" "$main"; fi
# Reload even when the main file is unchanged, for newly added domains.
changed=1
# The dedicated systemd unit validates the config as www-data in its first
# ExecReload command, before sending HUP. Do not switch UID inside the
# restricted socket worker: that is not supported in its sandbox.
# A failed validation/reload triggers the existing EXIT rollback.
systemctl reload "$service"
for f in "${entries[@]}"; do
    domain=${f##*/}; domain=${domain%.conf}; ok=0
    kind=$(python3 -I -B "$ROOT/installer/managed-domain-request.py" --inspect "$domain") || fail "Unsafe native domain configuration: $domain"
    if [[ $kind != managed ]]; then
        kind=$(python3 -I -B "$ROOT/installer/enable-account-php.py" --inspect "$domain") || fail "Unsafe dynamic site configuration: $domain"
    fi
    if [[ $kind == dynamic || $kind == managed ]]; then
        # Never execute tenant PHP or read tenant files as root in provisioning.
        for i in {1..10}; do
            if [[ $(curl --noproxy '*' -sS --max-time 3 --cacert "$certs/$domain/cert.pem" --resolve "$domain:8444:127.0.0.1" "https://$domain:8444/__bluecloude_runtime_check" -o /dev/null -w '%{http_code}' 2>/dev/null) == 204 ]]; then ok=1; break; fi
            sleep 1
        done
        (( ok )) || fail "HTTPS dynamic routing verification failed: $domain"
        printf '[hosting] Verified TLS routing for dynamic site %s (not PHP application health)\n' "$domain"
        continue
    fi
    document_root=$(preview_document_root "$domain" "$docs") || fail "Invalid active root: $domain"
    for i in {1..10}; do
        if curl --noproxy '*' -fsS --max-time 3 --cacert "$certs/$domain/cert.pem" --resolve "$domain:8444:127.0.0.1" "https://$domain:8444/" -o "$stage/response" 2>/dev/null && cmp -s "$stage/response" "$document_root/index.html"; then ok=1; break; fi
        sleep 1
    done
    (( ok )) || fail "HTTPS verification failed: $domain"
    printf '[hosting] Verified HTTPS for %s (local self-signed certificate)\n' "$domain"
done
if ! preview_wait_loopback_listener 8444 15; then
    preview_service_diagnostics "$service"
    fail 'Unexpected HTTPS preview listener.'
fi
