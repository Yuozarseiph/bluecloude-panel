#!/usr/bin/env bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run with sudo on the test VM'; exit 1; }
[[ $(cat /etc/hosting-panel/phase0-installed) == 0.5.26 ]] || { echo 'FAIL: installed release marker' >&2; exit 1; }
[[ $(readlink -f /opt/hosting-panel/current) == /opt/hosting-panel/releases/0.5.26 ]] || { echo 'FAIL: installed release path' >&2; exit 1; }
echo 'Release metadata: 0.5.26 (OK)'
port=$(cat /etc/hosting-panel/port)
[[ $port =~ ^[0-9]{4,5}$ ]] || exit 1
url=https://127.0.0.1:$port
cert=/etc/hosting-panel/tls/cert.pem
get(){ curl --noproxy '*' --fail --silent --show-error --max-time 8 --cacert "$cert" "$url$1"; }
for service in hosting-panel-agent.socket hosting-panel-api.service bluecloude-site-create.socket bluecloude-static-publish.socket; do systemctl is-active --quiet "$service"; done
get / | grep '<div id="root">' >/dev/null
get /api/v1/health | python3 -c 'import json,sys; assert json.load(sys.stdin)=={"status":"ok"}'
status(){ curl --noproxy '*' --cacert "$cert" -sS --max-time 8 -o /dev/null -w '%{http_code}' "$url$1"; }
[[ $(status /api/v1/agent/ping) == 401 ]]
[[ $(status /api/v1/auth/session) == 401 ]]
[[ $(status /api/v1/admin/users) == 401 ]]
[[ $(status /api/v1/admin/metrics) == 401 ]]
[[ $(stat -c '%U:%G:%a' /var/lib/hosting-panel) == hosting-panel-api:hosting-panel-api:700 ]]
[[ $(stat -c '%U:%G:%a' /var/lib/hosting-panel/panel.sqlite3) == hosting-panel-api:hosting-panel-api:600 ]]
[[ $(status /api/v1/admin/hosting) == 401 ]]
[[ $(status /api/v1/account/sites) == 401 ]]
runuser -u hosting-panel-api -- python3 -c 'import sqlite3; c=sqlite3.connect("file:/var/lib/hosting-panel/panel.sqlite3?mode=ro",uri=True); assert c.execute("select max(version) from schema_migrations").fetchone()==(8,)'
echo 'PASS: hosting schema v8 and anonymous hosting denial.'
echo 'Anonymous API denied; private SQLite permissions OK.' 
[[ $(stat -c '%U:%G:%a' /run/hosting-panel/site-create.sock) == root:hosting-panel-api:660 ]]
runuser -u nobody -- python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); r=s.connect_ex("/run/hosting-panel/site-create.sock"); sys.exit(0 if r==13 else 1)'
[[ $(status /api/v1/admin/roles) == 401 ]]
[[ $(status /api/v1/admin/preview-sites/create) == 401 ]]
[[ $(status /api/v1/admin/preview-sites/files?domain=demo.test) == 401 ]]
[[ $(stat -c '%U:%G:%a' /run/hosting-panel/static-publish.sock) == root:hosting-panel-api:660 ]]
[[ $(stat -c '%U:%G:%a' /run/hosting-panel/mariadb.sock) == root:hosting-panel-api:660 ]]
runuser -u nobody -- python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); r=s.connect_ex("/run/hosting-panel/mariadb.sock"); sys.exit(0 if r==13 else 1)'
[[ $(stat -c '%U:%G:%a' /run/hosting-panel/account.sock) == root:hosting-panel-api:660 ]]
runuser -u nobody -- python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); r=s.connect_ex("/run/hosting-panel/account.sock"); sys.exit(0 if r==13 else 1)'
[[ $(stat -c '%U:%G:%a' /var/lib/bluecloude-preview-sites/.bluecloude-backups) == root:root:700 ]]
runuser -u nobody -- python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); r=s.connect_ex("/run/hosting-panel/static-publish.sock"); sys.exit(0 if r==13 else 1)'
echo 'PASS: restricted static publication socket and private rollback directory.'
[[ $(stat -c '%U:%G:%a' /run/hosting-panel/agent.sock) == root:hosting-panel-api:660 ]]
[[ $(systemctl show -p User --value hosting-panel-api.service) == hosting-panel-api ]]
[[ $(systemctl show -p User --value hosting-panel-agent.service) == root ]]
runuser -u nobody -- python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); r=s.connect_ex("/run/hosting-panel/agent.sock"); sys.exit(0 if r==13 else 1)'
[[ $(ss -H -ltn "sport = :$port" | awk '{print $4}') == "127.0.0.1:$port" ]]
[[ $(curl --noproxy '*' -sS -o /dev/null -w '%{http_code}' --cacert "$cert" "$url/.env") == 404 ]]
[[ $(curl --noproxy '*' -sS -o /dev/null -w '%{http_code}' --cacert "$cert" "$url/index.php") == 404 ]]
runuser -u hosting-panel-api -- /opt/hosting-panel/current/bin/panel-cli status
# Regression: opening the UI from an external link must work, but APIs must not.
nav_status(){ curl --noproxy '*' -sS --max-time 8 -o /dev/null -w '%{http_code}' --cacert "$cert" -H 'Sec-Fetch-Site: cross-site' -H 'Sec-Fetch-Mode: navigate' -H "Sec-Fetch-Dest: $1" "$url$2"; }
assert_nav(){
 local actual
 actual=$(nav_status "$1" "$2")
 printf 'Cross-site %s %s: HTTP %s (expected %s)\n' "$1" "$2" "$actual" "$3"
 [[ $actual == "$3" ]] || { echo 'FAIL: cross-site regression' >&2; return 1; }
}
assert_nav document / 200
assert_nav iframe / 403
assert_nav document /api/v1/health 403
assert_nav document /api/v1/agent/ping 403
# Verify the named management host and retain the independent loopback recovery URL.
panel_domain=$(cat /etc/hosting-panel/panel-domain)
[[ $panel_domain =~ ^[a-z0-9.-]+\.test$ ]]
[[ $(curl --noproxy '*' --cacert "$cert" --resolve "$panel_domain:$port:127.0.0.1" -fsS --max-time 8 "https://$panel_domain:$port/api/v1/health") == '{"status":"ok"}' ]]
[[ $(curl --noproxy '*' --cacert "$cert" --resolve "$panel_domain:$port:127.0.0.1" -sS --max-time 8 -o /dev/null -w '%{http_code}' "https://$panel_domain:$port/api/v1/auth/session") == 401 ]]
[[ $(curl --noproxy '*' --cacert "$cert" -H 'Host: unconfigured.invalid' -sS --max-time 8 -o /dev/null -w '%{http_code}' "$url/") == 403 ]]
echo 'PASS: reserved named panel TLS and Host policy; loopback recovery retained.'
echo 'v0.5.26 VM smoke checks passed. Run tests/test-auth-live.sh for authenticated checks.'
