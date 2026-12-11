#!/usr/bin/env bash
# Roll back the management preview to the authenticated v0.3.0 release.
set -Eeuo pipefail
[[ $EUID == 0 && $# == 0 ]] || { echo 'Usage: sudo bash installer/rollback.sh' >&2; exit 1; }
base=/opt/hosting-panel; etc=/etc/hosting-panel; old=$base/releases/0.3.0; new=$base/releases/0.4.0
unit=/etc/systemd/system/hosting-panel-api.service
exec 9>/run/lock/hosting-panel-install.lock
flock -n 9
[[ $(cat "$etc/phase0-installed") == 0.4.0 && $(readlink -f "$base/current") == "$new" && -f $new/build-manifest/previous-api.service && -x $old/bin/panel-api ]]
port=$(cat "$etc/port"); [[ $port =~ ^[0-9]{4,5}$ ]]
[[ $(ss -H -ltn "sport = :$port" | awk '{print $4}') == "127.0.0.1:$port" ]]
switch(){ ln -s "$1" "$base/.rollback.$$"; mv -Tf "$base/.rollback.$$" "$base/current"; }
mark(){ printf '%s\n' "$1" > "$etc/.rollback.$$"; chmod 0644 "$etc/.rollback.$$"; mv -Tf "$etc/.rollback.$$" "$etc/phase0-installed"; }
changed=0
cleanup(){ rc=$?; trap - EXIT; set +e; if (( rc != 0 && changed )); then echo 'Rollback failed; attempting to restore v0.4.0.' >&2; systemctl stop hosting-panel-api.service; rm -f "$base/.rollback.$$" "$etc/.rollback.$$"; switch "$new"; mark 0.4.0; install -m 0644 "$new/build-manifest/api.service" "$unit"; systemctl daemon-reload; systemctl start hosting-panel-api.service; fi; rm -f "$base/.rollback.$$" "$etc/.rollback.$$"; exit "$rc"; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
changed=1
systemctl stop hosting-panel-api.service
install -m 0644 "$new/build-manifest/previous-api.service" "$unit"
systemctl daemon-reload
switch "$old"
systemctl start hosting-panel-api.service
for i in {1..15}; do
 if curl --noproxy '*' --cacert "$etc/tls/cert.pem" -fsS --max-time 5 "https://127.0.0.1:$port/api/v1/health" >/dev/null 2>&1; then break; fi
 (( i < 15 )) || exit 1; sleep 1
done
[[ $(curl --noproxy '*' --cacert "$etc/tls/cert.pem" -sS --max-time 8 -o /dev/null -w '%{http_code}' "https://127.0.0.1:$port/api/v1/agent/ping") == 401 ]] || exit 1
mark 0.3.0
changed=0
archived="$base/releases/.rollback-0.4.0-$(date +%s)-$$"
if mv -T "$new" "$archived"; then printf 'Retained authenticated release: %s\n' "$archived"; else echo 'Could not archive inactive release; manual review required before re-upgrade.' >&2; fi
echo 'Rollback complete. v0.3.0 is authenticated; keep access loopback-only. SQLite state and v0.4.0 files retained.'
