#!/usr/bin/env bash
# Actual installed API + agent + SQLite + real Chromium. No fake service.
set -Eeuo pipefail
[[ $EUID != 0 && -t 0 ]] || { echo 'Run interactively as the regular SSH user.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
[[ $# == 0 ]] || { echo 'Usage: bash tests/test-auth-live.sh' >&2; exit 1; }
[[ $(cat /etc/hosting-panel/phase0-installed) == 0.3.0 ]]
sudo bash tests/test-vm.sh
port=$(cat /etc/hosting-panel/port)
[[ $port =~ ^[0-9]{4,5}$ ]]
cert=/etc/hosting-panel/tls/cert.pem
work=$(mktemp -d)
credential_dir=''
trap 'rm -rf -- "$work"; if [[ -n $credential_dir ]]; then rm -rf -- "$credential_dir"; fi' EXIT
# A password file is needed only for the isolated Playwright worker. Keep it
# in a private tmpfs directory; never write credentials to the checkout.
credential_dir=$(mktemp -d /dev/shm/bluecloude-e2e.XXXXXXXX)
[[ $(stat -f -c %T "$credential_dir") == tmpfs ]] || { echo 'Private tmpfs required for credentials.' >&2; exit 1; }
if [[ -f /opt/hosting-panel/current/build-manifest/git-commit ]]; then
    [[ $(git rev-parse HEAD) == "$(cat /opt/hosting-panel/current/build-manifest/git-commit)" ]] || { echo 'Checkout differs from deployed commit.' >&2; exit 1; }
fi
mkdir "$work/source"
git archive --format=tar HEAD | tar -xf - -C "$work/source"
cd "$work/source"
source installer/prepare-node.sh "$work"
(cd panel-ui && npm ci --no-audit --no-fund && npm test && ./node_modules/.bin/playwright install chromium)
sudo -v
# The private file contains real credentials only during this interactive test.
# Neither credentials nor session tokens are printed or passed as CLI arguments.
python3 - "$port" "$cert" "$credential_dir/credentials.json" <<'PY'
import getpass, http.client, json, os, ssl, subprocess, sys, time
port, cert, credential_file = sys.argv[1:]
port = int(port)
origin = f'https://127.0.0.1:{port}'
ctx = ssl.create_default_context(cafile=cert)
def call(method, path, body=None, cookie=None, csrf=None, origin_header=None):
    conn = http.client.HTTPSConnection('127.0.0.1', port, context=ctx, timeout=10)
    headers = {'Accept':'application/json'}
    if body is not None:
        body = json.dumps(body).encode()
        headers['Content-Type'] = 'application/json'
        headers['Origin'] = origin if origin_header is None else origin_header
    if cookie: headers['Cookie'] = cookie
    if csrf: headers['X-CSRF-Token'] = csrf
    try:
        conn.request(method, '/api/v1/'+path, body=body, headers=headers)
        response = conn.getresponse()
        raw = response.read(65536)
        return response.status, json.loads(raw), response.getheader('Set-Cookie')
    finally: conn.close()
def expect(response, status, label):
    if response[0] != status:
        raise SystemExit(f'FAIL: {label}: HTTP {response[0]}, expected {status}')
    print(f'PASS: {label} (HTTP {status})', flush=True)
    return response
print('Administrator username [admin]: ',end='',flush=True)
with open('/dev/tty', 'r') as tty: login = tty.readline().strip() or 'admin'
password = getpass.getpass('Administrator password (hidden): ')
expect(call('GET','agent/ping'),401,'anonymous agent access denied')
expect(call('POST','auth/login',{'login':login,'password':password},origin_header='https://invalid.example'),403,'foreign origin denied')
expect(call('POST','auth/login',{'login':login,'password':'incorrect synthetic test password'}),401,'incorrect password denied')
r = expect(call('POST','auth/login',{'login':login,'password':password}),200,'real administrator login')
header = r[2] or ''
assert header.startswith('__Host-bluecloude_session=') and all(x in header.lower() for x in ('secure','httponly','samesite=lax','path=/'))
cookie = header.split(';',1)[0]
try:
    r = expect(call('GET','auth/session',cookie=cookie),200,'read active session')
    assert r[1]['role']=='admin' and r[1]['login']==login.lower()
    csrf=r[1]['csrf_token']
    r=expect(call('GET','agent/ping',cookie=cookie),200,'real privileged agent connection')
    assert r[1]['status']=='ok' and r[1]['agent_version']=='0.2.0'
    expect(call('POST','auth/logout',{},cookie=cookie),403,'logout without CSRF denied')
    print('Restarting only panel API to test persisted session...',flush=True)
    subprocess.run(['sudo','systemctl','restart','hosting-panel-api.service'],check=True)
    for _ in range(20):
        try:
            if call('GET','health')[0]==200: break
        except (OSError,http.client.HTTPException): pass
        time.sleep(1)
    else: raise SystemExit('FAIL: API did not recover')
    r=expect(call('GET','auth/session',cookie=cookie),200,'session survives actual systemd restart')
    assert r[1]['csrf_token']==csrf
    expect(call('POST','auth/logout',{},cookie=cookie,csrf=csrf),200,'authenticated logout')
    expect(call('GET','auth/session',cookie=cookie),401,'revoked token denied')
finally:
    try:
        current=call('GET','auth/session',cookie=cookie)
        if current[0]==200: call('POST','auth/logout',{},cookie=cookie,csrf=current[1]['csrf_token'])
    except (OSError,http.client.HTTPException): pass
fd=os.open(credential_file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f: json.dump({'login':login,'password':password},f)
PY
cd panel-ui
printf '\n[live] Real Chromium login, dashboard, refresh, theme and logout\n'
env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy \
    PANEL_E2E_URL="https://127.0.0.1:$port" PANEL_E2E_CERT="$cert" PANEL_E2E_CREDENTIAL_FILE="$credential_dir/credentials.json" npm run test:e2e
rm -f -- "$credential_dir/credentials.json"
echo 'Live authentication acceptance passed. Actual installed service and Chromium verified.'
