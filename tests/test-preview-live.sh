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
management=$(cat /etc/hosting-panel/panel-domain)
preview_domain_valid "$management" || fail 'Invalid management hostname.'
[[ $(status "$management" GET /) == 404 ]] || fail 'Management domain leaked into hosting HTTP.'
if curl --noproxy '*' -fsS --max-time 5 --resolve "$management:8444:127.0.0.1" --cacert /etc/hosting-panel/tls/cert.pem "https://$management:8444/" >/dev/null 2>&1; then fail 'Management hostname leaked into hosting HTTPS.'; fi
shopt -s nullglob
entries=(/etc/hosting-panel/preview-sites/*.conf)
(( ${#entries[@]} > 0 )) || fail 'No configured preview domain.'
for f in "${entries[@]}"; do
 domain=${f##*/}; domain=${domain%.conf}; cert=/etc/hosting-panel/preview-tls/$domain/cert.pem
 [[ $domain =~ ^[a-z0-9.-]+\.test$ ]] || fail 'Invalid domain inventory.'
 [[ $domain != "$management" && $domain != *."$management" ]] || fail 'Reserved management namespace appears in hosted inventory.'
 [[ $(stat -c '%U:%G:%a' "${cert%/*}/key.pem") == root:www-data:640 ]] || fail 'Unexpected private key permission.'
 kind=$(python3 -I "$ROOT/installer/enable-account-php.py" --inspect "$domain") || fail 'Unsafe dynamic vhost pair.'
 if [[ $kind == dynamic ]]; then
  [[ $(status "$domain" GET /__bluecloude_runtime_check) == 204 ]] || fail 'Dynamic HTTP route unavailable.'
  [[ $(curl --noproxy '*' -sS --max-time 5 --cacert "$cert" --resolve "$domain:8444:127.0.0.1" "https://$domain:8444/__bluecloude_runtime_check" -o /dev/null -w '%{http_code}') == 204 ]] || fail 'Dynamic TLS route unavailable.'
  [[ $(status "$domain" GET /.env) == 404 && $(status "$domain" GET /config.PHP) == 404 && $(status "$domain" GET /config.php.bak) == 404 ]] || fail 'Dynamic private path accepted.'
  echo "PASS: $domain dynamic HTTP/TLS routing and private path restrictions (not application health)."
  continue
 fi
 if [[ -f /etc/hosting-panel/managed-domains/$domain && ! -L /etc/hosting-panel/managed-domains/$domain ]]; then
  # Native account domains serve from the account home; compare with the actual vhost root.
  root=$(awk '$1=="root"{sub(/;$/,"",$2); print $2}' "$f")
  [[ $root == /var/lib/bluecloude-preview-sites/.account-homes/bcacct-*/* && $(wc -l <<<"$root") == 1 ]] || fail 'Unexpected native document root.'
 else
  root=$(preview_document_root "$domain" /var/lib/bluecloude-preview-sites)
 fi
 if [[ -f $root/index.html ]]; then
  curl --noproxy '*' -fsS --max-time 5 -H "Host: $domain" "$url/" | cmp - "$root/index.html"
  curl --noproxy '*' -fsS --max-time 5 --cacert "$cert" --resolve "$domain:8444:127.0.0.1" "https://$domain:8444/" | cmp - "$root/index.html"
 else
  curl --noproxy '*' -fsS --max-time 5 -H "Host: $domain" "$url/" >/dev/null
  curl --noproxy '*' -fsS --max-time 5 --cacert "$cert" --resolve "$domain:8444:127.0.0.1" "https://$domain:8444/" >/dev/null
 fi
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
