#!/usr/bin/env bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run with sudo on the test VM'; exit 1; }
[[ $(cat /etc/hosting-panel/phase0-installed) == 0.2.0 ]] || { echo 'FAIL: installed release marker' >&2; exit 1; }
[[ $(readlink -f /opt/hosting-panel/current) == /opt/hosting-panel/releases/0.2.0 ]] || { echo 'FAIL: installed release path' >&2; exit 1; }
echo 'Release metadata: 0.2.0 (OK)'
port=$(cat /etc/hosting-panel/port)
[[ $port =~ ^[0-9]{4,5}$ ]] || exit 1
url=https://127.0.0.1:$port
cert=/etc/hosting-panel/tls/cert.pem
get(){ curl --noproxy '*' --fail --silent --show-error --max-time 8 --cacert "$cert" "$url$1"; }
for service in hosting-panel-agent.socket hosting-panel-api.service; do systemctl is-active --quiet "$service"; done
get / | grep '<div id="root">' >/dev/null
get /api/v1/health | python3 -c 'import json,sys; assert json.load(sys.stdin)=={"status":"ok"}'
get /api/v1/agent/ping | python3 -c 'import json,sys; assert json.load(sys.stdin)=={"status":"ok","agent_version":"0.2.0"}'
systemctl is-active --quiet hosting-panel-agent.service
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
echo 'Phase 0 VM smoke checks passed. Browser E2E is separate.'
