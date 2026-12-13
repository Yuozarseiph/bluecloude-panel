#!/usr/bin/env bash
# Provision the loopback hosting preview, independently of the API release.
set -Eeuo pipefail
umask 022
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 && $# == 0 ]] || fail 'Run via install.sh or update.sh with root privileges.'
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 && -d /run/systemd/system ]] || fail 'Ubuntu 24.04 with systemd required.'
base=/etc/hosting-panel
[[ -d $base && ! -L $base && $(stat -c '%u:%a' "$base") == 0:755 ]] || fail 'Unsafe or missing panel configuration directory.'
[[ $(cat "$base/phase0-installed") == 0.7.0 && $(readlink -f /opt/hosting-panel/current) == /opt/hosting-panel/releases/0.7.0 ]] || fail 'Active v0.7.0 required.'
[[ $(cat "$base/port") != 8080 && $(cat "$base/port") != 8444 ]] || fail 'Preview port 8080 or 8444 conflicts with the panel port.'
systemctl is-active --quiet hosting-panel-api.service || fail 'Panel API is not active.'
exec 8>/run/lock/bluecloude-nginx-provision.lock
flock -n 8 || fail 'Another Nginx provisioning operation is running.'
service=bluecloude-preview-nginx.service
if ! systemctl is-active --quiet "$service"; then
    [[ -z $(ss -H -ltn 'sport = :8080') && -z $(ss -H -ltn 'sport = :8444') ]] || fail 'Port 8080 or 8444 is already occupied; no existing listener will be changed.'
fi
# Protect an existing operator-managed web server. For a fresh package install,
# suppress package service startup with a temporary Debian service policy and
# mask ONLY the new distribution default nginx.service. Leave that mask in
# place so later package upgrades cannot expose the default vhost on port 80.
if [[ ! -x /usr/sbin/nginx ]]; then
    printf '[hosting] Installing Ubuntu Nginx package\n'
    policy=/usr/sbin/policy-rc.d
    mask=/etc/systemd/system/nginx.service
    marker=$base/preview-nginx-package-managed
    if [[ -e $policy || -L $policy ]]; then
        fail 'Existing policy-rc.d detected; refusing to replace the host service policy. Install Nginx under the existing policy, then retry update.'
    fi
    if [[ -e $mask || -L $mask ]]; then
        [[ -L $mask && $(readlink "$mask") == /dev/null && -f $marker && ! -L $marker && $(stat -c '%u:%a:%h' "$marker") == 0:644:1 && $(cat "$marker") == bluecloude-preview ]] || fail 'Existing nginx.service override; refusing to modify it.'
    else
        [[ $(systemctl show -p LoadState --value nginx.service) == not-found ]] || fail 'Existing Nginx unit found; refusing to modify it.'
        [[ ! -e $marker && ! -L $marker ]] || fail 'Inconsistent managed Nginx marker; inspect before retrying.'
        # Do not stop or mask a pre-existing nginx installation or configuration.
        [[ ! -e /etc/nginx && ! -L /etc/nginx ]] || fail 'Existing Nginx configuration found; refusing fresh automatic installation.'
        (set -o noclobber; printf 'bluecloude-preview\n' > "$marker")
        if ! ln -s /dev/null "$mask"; then rm -f -- "$marker"; fail 'Could not reserve default nginx.service mask.'; fi
        systemctl daemon-reload
    fi
    temp=$(mktemp /usr/sbin/.bluecloude-policy.XXXXXXXX)
    policy_owned=0
    cleanup(){
        rc=$?; trap - EXIT
        if (( policy_owned )) && [[ $policy -ef $temp ]]; then rm -f -- "$policy"; fi
        rm -f -- "$temp"
        exit "$rc"
    }
    trap cleanup EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    cat > "$temp" <<'POLICY'
#!/bin/sh
# Deny service actions during this dedicated preview package transaction.
case "$1" in nginx|nginx.service) exit 101;; esac
exit 0
POLICY
    chmod 0755 "$temp"
    ln -- "$temp" "$policy" || fail 'Service policy appeared during provisioning; not overwritten.'
    policy_owned=1
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install -y --no-install-recommends nginx
    [[ -x /usr/sbin/nginx ]] || fail 'Nginx package did not install its executable.'
    ! systemctl is-active --quiet nginx.service || fail 'Unexpected distribution Nginx activation; inspect before continuing.'
    [[ $(readlink "$mask") == /dev/null ]] || fail 'Distribution Nginx mask changed unexpectedly.'
    # Remove only our policy; never overwrite another operator's policy.
    [[ $policy -ef $temp ]] || fail 'Temporary service policy changed unexpectedly.'
    rm -f -- "$policy" "$temp"
    policy_owned=0
    trap - EXIT INT TERM
else
    printf '[hosting] Existing Nginx executable found; default service and configuration unchanged\n'
fi
printf '[hosting] Configuring and starting the dedicated local Nginx service\n'
bash "$ROOT/installer/preview-sites.sh" setup
# A first-run demonstration belongs only to an entirely empty local preview.
# Never overwrite an existing site or an orphaned directory.
configs=$base/preview-sites
docs=/var/lib/bluecloude-preview-sites
source "$ROOT/installer/deployment-profile.sh"
profile=$(bluecloude_profile)
if [[ $profile != server && -z $(find "$configs" -mindepth 1 -maxdepth 1 -print -quit) && -z $(find "$docs" -mindepth 1 -maxdepth 1 ! -name '.*' -print -quit) ]]; then
    source "$ROOT/panel-agent/drivers/nginx/preview-config.sh"
    panel_domain=$(cat "$base/panel-domain")
    preview_domain_valid "$panel_domain" || fail 'Invalid management hostname.'
    domain=demo.test
    if [[ $domain == "$panel_domain" || $domain == *."$panel_domain" ]]; then domain=website.test; fi
    default_domain=$domain
    if [[ -t 0 ]]; then
        while true; do
            printf 'Local hosting domain (.test only) [%s]: ' "$default_domain"
            IFS= read -r domain || fail 'Domain setup cancelled.'
            domain=${domain:-$default_domain}
            if preview_domain_valid "$domain" && [[ $domain != "$panel_domain" && $domain != *."$panel_domain" ]]; then break; fi
            printf 'Invalid or reserved domain. Use an unused lowercase name ending in .test.\n' >&2
        done
    fi
    printf '[hosting] Creating initial local demonstration site %s\n' "$domain"
    bash "$ROOT/installer/preview-sites.sh" create "$domain"
fi
systemctl is-enabled --quiet "$service" || fail 'Preview service is not enabled for reboot.'
systemctl is-active --quiet "$service" || fail 'Preview service is not active.'
source "$ROOT/panel-agent/drivers/nginx/preview-config.sh"
if ! preview_wait_loopback_listener 8080 15; then
    preview_service_diagnostics "$service"
    fail 'Unexpected HTTP preview listener.'
fi
bash "$ROOT/installer/provision-preview-tls.sh"
printf '[hosting] Nginx ready on loopback HTTP 8080 and HTTPS 8444. Certificates are local self-signed certificates, not publicly trusted.\n'
