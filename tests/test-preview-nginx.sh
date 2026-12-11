#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo "Run the independent preview test as an unprivileged user, without sudo." >&2; exit 1; }
export LC_ALL=C
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
source "$ROOT/panel-agent/drivers/nginx/preview-config.sh"
command -v nginx >/dev/null || { echo 'nginx required for this independent test' >&2; exit 1; }
# Guard the privilege boundary: systemd, not the restricted worker, must
# perform configuration validation under the service account before HUP.
python3 - "$ROOT" <<'RELOAD_CONTRACT'
from pathlib import Path
import sys
root = Path(sys.argv[1])
unit = (root / 'installer/systemd/bluecloude-preview-nginx.service').read_text().splitlines()
assert 'User=www-data' in unit and 'Group=www-data' in unit
assert [line for line in unit if line.startswith('ExecReload=')] == [
    'ExecReload=/usr/sbin/nginx -t -q -c /etc/hosting-panel/preview-nginx.conf',
    'ExecReload=/bin/kill -HUP $MAINPID',
]
worker = (root / 'installer/systemd/bluecloude-site-create@.service').read_text()
assert 'NoNewPrivileges=yes' in worker and 'ProtectSystem=strict' in worker
script = (root / 'installer/provision-preview-tls.sh').read_text()
assert not any(line.lstrip().startswith(('runuser ', 'su ', 'setpriv ')) for line in script.splitlines())
assert 'systemctl reload "$service"\nfor f in "${entries[@]}"' in script
print('PASS: worker reload contract retains systemd validation and sandboxing.')
RELOAD_CONTRACT

for name in demo.test sub.demo.test a-1.test; do preview_domain_valid "$name"; done
for name in test .test a..test a.com A.test -a.test a-.test 'a;foo.test' '../a.test' $'a\n.test'; do
 if preview_domain_valid "$name"; then echo "Accepted invalid name: $name" >&2; exit 1; fi
done
work=$(mktemp -d); pid=''; cleanup(){ if [[ -n $pid ]]; then kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; fi; rm -rf -- "$work"; }; trap cleanup EXIT
mkdir "$work/config" "$work/docs" "$work/runtime" "$work/tls" "$work/certs"
port=$(python3 - <<'PY'
import socket
with socket.socket() as s:
    s.bind(('127.0.0.1',0)); print(s.getsockname()[1])
PY
)
tlsport=$(python3 - <<'PYPORT'
import socket
with socket.socket() as s:
    s.bind(('127.0.0.1',0)); print(s.getsockname()[1])
PYPORT
)
[[ $port != "$tlsport" ]]
preview_main_config "$work/config" "$work/runtime" "$port" "$work/tls" > "$work/nginx.conf"
preview_tls_default_config "$tlsport" > "$work/tls/00-default.conf"
for d in demo.test other.test; do
 mkdir "$work/docs/$d"; preview_site_html "$d" > "$work/docs/$d/index.html"; preview_site_config "$d" "$work/docs" "$port" > "$work/config/$d.conf"
 mkdir "$work/certs/$d"
 openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 1 -subj '/CN=BlueCloude test' -addext "subjectAltName=DNS:$d" -keyout "$work/certs/$d/key.pem" -out "$work/certs/$d/cert.pem" >/dev/null 2>&1
 preview_tls_site_config "$d" "$work/docs" "$tlsport" "$work/certs" > "$work/tls/$d.conf"
done
nginx -t -c "$work/nginx.conf" -p "$work/"
nginx -c "$work/nginx.conf" -p "$work/" -g 'daemon off;' > "$work/log" 2>&1 & pid=$!
preview_wait_loopback_listener "$port" 15
preview_wait_loopback_listener "$tlsport" 15
preview_wait_default_http "$port" 15
curl --noproxy '*' -fsS --max-time 3 -H 'Host: demo.test' "http://127.0.0.1:$port/" > "$work/out"
cmp "$work/out" "$work/docs/demo.test/index.html"
curl --noproxy '*' -fsS --max-time 3 -H 'Host: other.test' "http://127.0.0.1:$port/" > "$work/out"; cmp "$work/out" "$work/docs/other.test/index.html"
status(){ curl --noproxy '*' -sS --max-time 3 -o /dev/null -w '%{http_code}' -H "Host: $1" -X "$2" "http://127.0.0.1:$port$3"; }
[[ $(status unknown.test GET /) == 404 ]]
[[ $(status demo.test POST /) == 403 ]]
[[ $(status demo.test GET /.env) == 404 ]]
[[ $(status demo.test GET /secret.php) == 404 ]]
mkdir "$work/docs/demo.test/assets"
printf 'body{color:red}' > "$work/docs/demo.test/assets/site.css"
printf 'console.log(42)' > "$work/docs/demo.test/assets/app.js"
printf 'not public' > "$work/docs/demo.test/assets/secret.php"
printf 'not public' > "$work/docs/demo.test/assets/.hidden.txt"
ln -s /etc/passwd "$work/docs/demo.test/assets/link.txt"
for f in site.css app.js; do
 curl --noproxy '*' -fsS --max-time 3 -H 'Host: demo.test' "http://127.0.0.1:$port/assets/$f" | cmp - "$work/docs/demo.test/assets/$f"
 curl --noproxy '*' -fsS --max-time 3 --cacert "$work/certs/demo.test/cert.pem" --resolve "demo.test:$tlsport:127.0.0.1" "https://demo.test:$tlsport/assets/$f" | cmp - "$work/docs/demo.test/assets/$f"
 [[ $(status other.test GET "/assets/$f") == 404 ]]
done
[[ $(status demo.test POST /assets/site.css) == 403 ]]
[[ $(status demo.test GET /assets/secret.php) == 404 ]]
[[ $(status demo.test GET /assets/.hidden.txt) == 404 ]]
[[ $(status demo.test GET /assets/link.txt) == 404 ]]
curl --noproxy '*' -fsSI --max-time 3 -H 'Host: demo.test' "http://127.0.0.1:$port/assets/site.css" | grep -qi '^Content-Type: text/css'
curl --noproxy '*' -fsSI --max-time 3 -H 'Host: demo.test' "http://127.0.0.1:$port/assets/app.js" | grep -qi '^Content-Type: application/javascript'
echo 'PASS: static assets, MIME types, site separation, rejected symlinks, hidden paths and PHP.'
for d in demo.test other.test; do
 curl --noproxy '*' -fsS --max-time 3 --cacert "$work/certs/$d/cert.pem" --resolve "$d:$tlsport:127.0.0.1" "https://$d:$tlsport/" > "$work/out"
 cmp "$work/out" "$work/docs/$d/index.html"
done
if curl --noproxy '*' -fsS --max-time 3 --cacert "$work/certs/demo.test/cert.pem" --resolve "unknown.test:$tlsport:127.0.0.1" "https://unknown.test:$tlsport/" >/dev/null 2>&1; then exit 1; fi
echo 'PASS: actual Nginx serves two separate static preview roots over HTTP and verified HTTPS; rejects unknown host, POST and unsupported paths.' 
# Only the disposable fixtures above contain deliberately unsafe objects.
rm -- "$work/docs/demo.test/assets/secret.php" "$work/docs/demo.test/assets/.hidden.txt" "$work/docs/demo.test/assets/link.txt"
python3 -B - "$ROOT/installer/static-publish-request.py" "$work" "$port" "$tlsport" <<'FILE_MANAGER'
import base64,importlib.util,json,os,subprocess,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location('publisher',sys.argv[1])
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
work=Path(sys.argv[2]);site=work/'docs/demo.test';backup=work/'backup';pending=work/'pending';owner=os.getuid()
original=(site/'index.html').read_bytes()
other=(work/'docs/other.test/index.html').read_bytes()
def web(domain,route,https=False):
    port=sys.argv[4] if https else sys.argv[3]
    cmd=['curl','--noproxy','*','-fsS','--max-time','4','--resolve',f'{domain}:{port}:127.0.0.1']
    if https: cmd+=['--cacert',str(work/'certs'/domain/'cert.pem')]
    return subprocess.check_output(cmd+[f'{"https" if https else "http"}://{domain}:{port}{route}'])
def verify():
    for https in (False,True):
        assert web('demo.test','/',https)==(site/'index.html').read_bytes()
        assert web('other.test','/',https)==other
revision=p.manifest(site,owner)['revision']
new=b'<!doctype html><h1>Updated by File Manager</h1>'
cmd=dict(action='replace',path='index.html',revision=revision,content=base64.b64encode(new).decode())
p.edit(site,backup,pending,json.dumps(cmd).encode(),verify,owner)
assert web('demo.test','/')==new
revision=p.manifest(site,owner)['revision']
cmd=dict(action='create',path='assets/new.txt',revision=revision,content=base64.b64encode(b'New file').decode())
p.edit(site,backup,pending,json.dumps(cmd).encode(),verify,owner)
assert web('demo.test','/assets/new.txt',True)==b'New file'
p.restore(site,backup,pending,verify,owner)
assert not (site/'assets/new.txt').exists()
assert web('demo.test','/',True)==new
assert web('other.test','/',True)==other
# An actual File Manager write can store hidden configuration, but neither
# HTTP nor HTTPS may serve it (including encoded dot and nested paths).
p.edit(site,backup,pending,json.dumps(dict(action='mkdir',path='.private',revision=p.manifest(site,owner)['revision'])).encode(),verify,owner)
for path in ('.htaccess','assets/.user.ini','.env','assets/.env.local','.private/secret.txt'):
    revision=p.manifest(site,owner)['revision']
    p.edit(site,backup,pending,json.dumps(dict(action='create',path=path,revision=revision,content='c2VjcmV0')).encode(),verify,owner)
    for https in (False,True):
        port=sys.argv[4] if https else sys.argv[3]
        for route in ('/'+path,'/'+path.replace('.','%2e',1),'/' + path.replace('.', '%2E')):
            cmd=['curl','--noproxy','*','-sS','--max-time','4','--resolve',f'demo.test:{port}:127.0.0.1','-o','/dev/null','-w','%{http_code}']
            if https: cmd+=['--cacert',str(work/'certs/demo.test/cert.pem')]
            assert subprocess.check_output(cmd+[f'{"https" if https else "http"}://demo.test:{port}{route}'])==b'404'
print('PASS: allowed dotfiles stored but never served via HTTP or HTTPS.')
assert original!=new
print('PASS: actual Nginx serves edited index and newly uploaded file; atomic restore and peer website unchanged.')
FILE_MANAGER
# Verify the installed helper's independent parser without root or live writes.
python3 -B - "$ROOT/installer/site-create-request.py" <<'WORKER'
import importlib.util,sys
spec=importlib.util.spec_from_file_location('site_worker',sys.argv[1])
worker=importlib.util.module_from_spec(spec);spec.loader.exec_module(worker)
from pathlib import Path
import re
root=Path(sys.argv[1]).resolve().parent.parent
api_source=(root/'panel-api/cmd/panel-api/main.go').read_text()
assert worker.RELEASE==re.search(r'const version = "([^"]+)"',api_source).group(1), 'worker release mismatch'
print('PASS: site worker release matches API release.')
for name in (b'demo.test',b'app.demo.test',b'a-1.test'):
    assert worker.valid(name),name
for name in (b'../a.test',b'a;id.test',b'a.test\n',b'a.com',b'A.test',b'.test',b'a'*64+b'.test',b'a.test\x00'):
    assert not worker.valid(name),name
print('PASS: independent privileged site request parser rejects unsafe names.')
WORKER
