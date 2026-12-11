#!/usr/bin/env bash
# Independent management hostname + leaf certificate; no web-server changes.
set -Eeuo pipefail
umask 077
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 && $# == 0 ]] || fail 'Use the installer/updater as the server operator.'
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
source "$ROOT/panel-agent/drivers/nginx/preview-config.sh"
base=/etc/hosting-panel; tls=$base/tls; config=$base/panel-domain
[[ $(cat "$base/phase0-installed") == 0.5.26 ]] || fail 'Active v0.5.26 required.'
[[ -d $base && ! -L $base && $(stat -c '%u:%a' "$base") == 0:755 ]] || fail 'Unsafe configuration directory.'
[[ -d $tls && ! -L $tls && $(stat -c '%u:%a' "$tls") == 0:755 ]] || fail 'Unsafe panel TLS directory.'
[[ -f $tls/key.pem && ! -L $tls/key.pem && $(stat -c '%U:%G:%a:%h' "$tls/key.pem") == root:hosting-panel-api:640:1 ]] || fail 'Unsafe panel key.'
[[ -f $tls/cert.pem && ! -L $tls/cert.pem && $(stat -c '%u:%a:%h' "$tls/cert.pem") == 0:644:1 ]] || fail 'Unsafe panel certificate.'
port=$(cat "$base/port"); [[ $port =~ ^[0-9]{4,5}$ ]] || fail 'Invalid panel port.'
lock=/run/lock/bluecloude-preview-sites.lock
if [[ ! -e $lock && ! -L $lock ]]; then
 (umask 022; set -o noclobber; : > "$lock") || fail 'Cannot create the hosting lock.'
fi
[[ -f $lock && ! -L $lock ]] || fail 'Unsafe hosting lock.'
case $(stat -c '%u:%g:%a:%h' -- "$lock") in
 0:0:600:1|0:0:644:1) ;;
 *) fail 'Unsafe hosting lock permissions.' ;;
esac
exec 9<>"$lock"
flock -n 9 || fail 'Another hosting operation is running.'
root_batch_guard=/var/lib/bluecloude-preview-sites/.root-batch-pending
[[ ! -e $root_batch_guard && ! -L $root_batch_guard ]] || fail 'Document-root recovery pending.'
# The API opens this same inode read-only for ownership transfers.
chmod 0644 -- "/proc/$$/fd/9"
reserved_ok(){
 local d=$1 f
 preview_domain_valid "$d" || return 1
 # Also reserve descendants of the panel hostname. Parent/sibling sites remain valid.
 shopt -s nullglob
 for f in "$base/preview-sites/$d.conf" "$base/preview-sites/"*."$d.conf" \
          "/var/lib/bluecloude-preview-sites/$d" /var/lib/bluecloude-preview-sites/*."$d" \
          "$base/preview-tls-conf/$d.conf" "$base/preview-tls-conf/"*."$d.conf" \
          "$base/preview-tls/$d" "$base/preview-tls/"*."$d"; do
     if [[ -e $f || -L $f ]]; then return 1; fi
 done
 return 0
}
verify_panel(){
 local d=$1
 for i in {1..20}; do
  if curl --noproxy '*' -fsS --max-time 3 --cacert "$tls/cert.pem" --resolve "$d:$port:127.0.0.1" "https://$d:$port/api/v1/health" >/dev/null 2>&1 &&
     curl --noproxy '*' -fsS --max-time 3 --cacert "$tls/cert.pem" "https://127.0.0.1:$port/api/v1/health" >/dev/null 2>&1; then return 0; fi
  sleep 1
 done
 return 1
}
if [[ -e $config || -L $config ]]; then
 [[ -f $config && ! -L $config && $(stat -c '%u:%a:%h' "$config") == 0:644:1 ]] || fail 'Unsafe reserved domain file.'
 domain=$(cat "$config"); reserved_ok "$domain" || fail 'Configured panel domain conflicts with hosting inventory.'
 verify_panel "$domain" || fail 'Existing panel domain/TLS verification failed; inspect before replacing the certificate.'
 printf '[panel] Existing management URL retained: https://%s:%s/\n' "$domain" "$port"
 exit 0
fi
[[ -t 0 ]] || fail 'Interactive first-time management domain setup is required.'
while true; do
 printf 'Management panel domain (.test only) [panel.bluecloude.test]: '
 IFS= read -r domain || fail 'Panel domain setup cancelled.'
 domain=${domain:-panel.bluecloude.test}
 if reserved_ok "$domain"; then break; fi
 echo 'Invalid or already hosted domain. Choose an unused lowercase .test name.' >&2
done
stage=$(mktemp -d "$base/.panel-domain.XXXXXXXX")
# Keep a private recovery copy even after successful activation.
backup=$(mktemp -d "$base/.panel-tls-backup.XXXXXXXX")
cp -p "$tls/key.pem" "$tls/cert.pem" "$backup/"
changed=0
cleanup(){
 rc=$?; trap - EXIT; set +e
 if (( rc != 0 && changed )); then
  echo 'Panel domain activation failed; restoring previous loopback certificate.' >&2
  systemctl stop hosting-panel-api.service
  rm -f -- "$config"
  install -m 0640 -o root -g hosting-panel-api "$backup/key.pem" "$tls/key.pem"
  install -m 0644 "$backup/cert.pem" "$tls/cert.pem"
  systemctl start hosting-panel-api.service || echo 'Recovery failed; inspect API service.' >&2
 fi
 rm -rf -- "$stage"
 exit "$rc"
}
trap cleanup EXIT; trap 'exit 130' INT; trap 'exit 143' TERM
openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 365 -subj '/CN=BlueCloude management' -addext "subjectAltName=DNS:$domain,DNS:localhost,IP:127.0.0.1" -addext 'basicConstraints=critical,CA:FALSE' -addext 'extendedKeyUsage=serverAuth' -keyout "$stage/key.pem" -out "$stage/cert.pem" 2>"$stage/openssl.log" || { cat "$stage/openssl.log" >&2; fail 'Panel certificate generation failed.'; }
openssl verify -CAfile "$stage/cert.pem" -purpose sslserver -verify_hostname "$domain" "$stage/cert.pem" >/dev/null
openssl verify -CAfile "$stage/cert.pem" -purpose sslserver -verify_hostname localhost "$stage/cert.pem" >/dev/null
openssl verify -CAfile "$stage/cert.pem" -purpose sslserver -verify_ip 127.0.0.1 "$stage/cert.pem" >/dev/null
chown root:hosting-panel-api "$stage/key.pem"; chmod 0640 "$stage/key.pem"; chmod 0644 "$stage/cert.pem"
printf '%s\n' "$domain" > "$stage/domain"; chmod 0644 "$stage/domain"
changed=1
systemctl stop hosting-panel-api.service
mv -Tf "$stage/key.pem" "$tls/key.pem"; mv -Tf "$stage/cert.pem" "$tls/cert.pem"; mv -Tf "$stage/domain" "$config"
systemctl start hosting-panel-api.service
verify_panel "$domain" || fail 'Panel HTTPS readiness check failed.'
printf '[panel] Management URL: https://%s:%s/ (local self-signed TLS)\n' "$domain" "$port"
printf '[panel] Emergency URL: https://localhost:%s/\n' "$port"
