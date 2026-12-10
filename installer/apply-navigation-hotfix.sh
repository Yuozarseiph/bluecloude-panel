#!/usr/bin/env bash
# Phase 0 v0.2.0 only. Preserve the running UI, Agent and TLS configuration.
set -Eeuo pipefail
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
step(){ printf '\n[hotfix] %s\n' "$*"; }
trap 'rc=$?; printf "ERROR: hotfix failed at line %s (exit %s): %s\n" "$LINENO" "$rc" "$BASH_COMMAND" >&2' ERR
[[ $EUID != 0 ]] || fail 'Run as your regular SSH user, without sudo.'
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
step 'Checking installed release and source'
[[ $(cat /etc/hosting-panel/phase0-installed) == 0.2.0 ]] || fail 'Expected installed release 0.2.0.'
[[ $(readlink -f /opt/hosting-panel/current) == /opt/hosting-panel/releases/0.2.0 ]] || fail 'Unexpected release directory.'
systemctl is-active --quiet hosting-panel-api.service || fail 'API service is not active.'
port=$(cat /etc/hosting-panel/port)
[[ $port =~ ^[0-9]{4,5}$ ]] && ((10#$port >= 1024 && 10#$port <= 65535)) || fail 'Invalid installed port.'
cert=/etc/hosting-panel/tls/cert.pem
[[ -r $cert ]] || fail 'TLS certificate cannot be read.'
url=https://127.0.0.1:$port
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp -a go.mod contracts panel-api "$work/"
rm -rf -- "$work/panel-api/web/dist"
mkdir -p "$work/panel-api/web/dist/assets"
step 'Recovering existing production UI (no npm download)'
python3 "$ROOT/installer/recover-ui.py" "$url" "$cert" "$work/panel-api/web/dist"
step 'Building corrected API as unprivileged user'
(cd "$work" && GOTOOLCHAIN=local CGO_ENABLED=0 go build -trimpath -o panel-api-hotfix ./panel-api/cmd/panel-api)
[[ $("$work/panel-api-hotfix" --version) == 0.2.0 ]] || fail 'Unexpected compiled API version.'
step 'Installing corrected binary; sudo will be used only for deployment'
sudo bash -s -- "$work/panel-api-hotfix" "$port" <<'ROOT_SCRIPT'
set -Eeuo pipefail
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
trap 'rc=$?; printf "ERROR: deployment failed at line %s (exit %s): %s\n" "$LINENO" "$rc" "$BASH_COMMAND" >&2' ERR
src=$1; port=$2
exec 9>/run/lock/hosting-panel-install.lock
flock -n 9 || fail 'Another installer is running.'
[[ $(cat /etc/hosting-panel/phase0-installed) == 0.2.0 ]] || fail 'Installed release changed.'
[[ $(readlink -f /opt/hosting-panel/current) == /opt/hosting-panel/releases/0.2.0 ]] || fail 'Release directory changed.'
unit=hosting-panel-api.service
target=/opt/hosting-panel/releases/0.2.0/bin/panel-api
cert=/etc/hosting-panel/tls/cert.pem
url=https://127.0.0.1:$port
backup=$(mktemp "$target.before-nav.XXXXXXXX")
cp -p -- "$target" "$backup"
new=$(mktemp "$target.new.XXXXXXXX")
changed=0
cleanup(){
 rc=$?; trap - EXIT
 rm -f -- "$new"
 if (( rc != 0 && changed == 1 )); then
  echo 'Hotfix failed; restoring previous API binary.' >&2
  restore=$(mktemp "$target.restore.XXXXXXXX")
  if cp -p -- "$backup" "$restore" && mv -fT -- "$restore" "$target"; then
   systemctl restart "$unit" || true
  else
   echo "Restore failed; original binary: $backup" >&2
  fi
 fi
 exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
install -o root -g root -m 0755 -- "$src" "$new"
changed=1
mv -fT -- "$new" "$target"
systemctl restart "$unit"
get(){ curl --noproxy '*' --cacert "$cert" -fsS --max-time 5 "$url$1"; }
for attempt in {1..15}; do
 if get /api/v1/agent/ping >/dev/null 2>&1; then break; fi
 (( attempt < 15 )) || fail 'API/Agent readiness check failed.'
 sleep 1
done
check(){
 local dest=$1 path=$2 expected=$3 actual
 actual=$(curl --noproxy '*' --cacert "$cert" -sS --max-time 8 -o /dev/null -w '%{http_code}' -H 'Sec-Fetch-Site: cross-site' -H 'Sec-Fetch-Mode: navigate' -H "Sec-Fetch-Dest: $dest" "$url$path")
 printf '[check] %s %s: HTTP %s (expected %s)\n' "$dest" "$path" "$actual" "$expected"
 [[ $actual == "$expected" ]] || fail 'Cross-site regression check failed.'
}
check document / 200
check iframe / 403
check document /api/v1/health 403
check document /api/v1/agent/ping 403
printf 'Navigation hotfix installed. Previous API binary: %s\n' "$backup"
ROOT_SCRIPT
