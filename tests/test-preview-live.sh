#!/usr/bin/env bash
# Independent acceptance of the actual installed hosting preview, including TLS.
set -Eeuo pipefail
fail(){ printf 'FAIL: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail 'Run with sudo to read the private certificate directories.'
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
source "$ROOT/panel-agent/drivers/nginx/preview-config.sh"
service=bluecloude-preview-nginx.service
systemctl is-active --quiet "$service" || fail 'Preview service inactive.'
systemctl is-enabled --quiet "$service" || fail 'Preview service not enabled.'
[[ $(systemctl show -p User --value "$service") == www-data ]] || fail 'Unexpected service user.'
for port in 8080 8444; do
 preview_wait_loopback_listener "$port" 0 || fail "Unexpected listener: $port"
done
url=http://127.0.0.1:8080
status(){ curl --noproxy '*' -sS --max-time 5 -o /dev/null -w '%{http_code}' -H "Host: $1" -X "$2" "$url$3"; }
[[ $(status unconfigured.invalid GET /) == 404 ]] || fail 'Unknown HTTP host accepted.'
shopt -s nullglob
entries=(/etc/hosting-panel/preview-sites/*.conf)
(( ${#entries[@]} > 0 )) || fail 'No configured preview domain.'
for f in "${entries[@]}"; do
 domain=${f##*/}; domain=${domain%.conf}; root=/var/lib/bluecloude-preview-sites/$domain; cert=/etc/hosting-panel/preview-tls/$domain/cert.pem
 [[ $domain =~ ^[a-z0-9.-]+\.test$ ]] || fail 'Invalid domain inventory.'
 [[ $(stat -c '%U:%G:%a' "${cert%/*}/key.pem") == root:www-data:640 ]] || fail 'Unexpected private key permission.'
 curl --noproxy '*' -fsS --max-time 5 -H "Host: $domain" "$url/" | cmp - "$root/index.html"
 curl --noproxy '*' -fsS --max-time 5 --cacert "$cert" --resolve "$domain:8444:127.0.0.1" "https://$domain:8444/" | cmp - "$root/index.html"
 if curl --noproxy '*' -fsS --max-time 5 --cacert "$cert" --resolve 'unconfigured.invalid:8444:127.0.0.1' 'https://unconfigured.invalid:8444/' >/dev/null 2>&1; then fail 'Unknown TLS host accepted.'; fi
 [[ $(status "$domain" POST /) == 403 ]] || fail 'POST accepted.'
 [[ $(status "$domain" GET /.env) == 404 ]] || fail 'Hidden file accepted.'
 [[ $(status "$domain" GET /secret.php) == 404 ]] || fail 'PHP path accepted.'
 echo "PASS: $domain HTTP, verified HTTPS, private key permissions and static restrictions."
done
if [[ -f /etc/hosting-panel/preview-nginx-package-managed ]]; then
 [[ $(readlink /etc/systemd/system/nginx.service) == /dev/null ]] || fail 'Managed default unit is not masked.'
 ! systemctl is-active --quiet nginx.service || fail 'Managed default service is active.'
fi
echo 'PASS: installed Nginx preview is enabled, unprivileged and loopback-only.'
