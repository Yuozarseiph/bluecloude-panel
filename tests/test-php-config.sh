#!/usr/bin/env bash
# Independent template/PHP CLI and real Nginx routing test, not a live FPM test.
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo 'Run as an unprivileged user.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
source "$ROOT/panel-agent/drivers/nginx/preview-config.sh"
source "$ROOT/panel-agent/drivers/php/preview-config.sh"
command -v php >/dev/null; command -v nginx >/dev/null
work=$(mktemp -d); pid=''; cleanup(){ if [[ -n $pid ]]; then kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; fi; rm -rf -- "$work"; }; trap cleanup EXIT
id=$(preview_php_id demo.test); other=$(preview_php_id other.test)
[[ $id == bcphp-2d46458e3d1630d7dfe6 && $id != "$other" ]]
if preview_php_id 'demo.test;id'; then exit 1; fi
if php_preview_fpm_config '../../evil'; then exit 1; fi
if preview_site_config demo.test "$work" 8080 "$other"; then exit 1; fi
php_preview_code demo.test > "$work/runtime.php"
php -n -l "$work/runtime.php"
php -n "$work/runtime.php" | python3 -c 'import json,sys,os; r=json.load(sys.stdin); assert r["domain"]=="demo.test" and r["sapi"]=="cli" and r["uid"]==os.getuid()!=0'
php_preview_fpm_config "$id" > "$work/fpm.conf"
grep -Fx "listen = /run/$id/fpm.sock" "$work/fpm.conf"
grep -Fx 'listen.acl_users = www-data' "$work/fpm.conf"
grep -Fx 'pm.max_children = 2' "$work/fpm.conf"
mkdir "$work/config" "$work/docs" "$work/runtime" "$work/tls" "$work/certs"
read -r port tlsport < <(python3 - <<'PY'
import socket
with socket.socket() as a,socket.socket() as b:
    a.bind(('127.0.0.1',0)); b.bind(('127.0.0.1',0)); print(a.getsockname()[1],b.getsockname()[1])
PY
)
preview_main_config "$work/config" "$work/runtime" "$port" "$work/tls" > "$work/nginx.conf"
preview_tls_default_config "$tlsport" > "$work/tls/00-default.conf"
for d in demo.test other.test; do
    mkdir "$work/docs/$d" "$work/certs/$d"; preview_site_html "$d" > "$work/docs/$d/index.html"
    openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 1 -subj '/CN=BlueCloude test' -addext "subjectAltName=DNS:$d" -keyout "$work/certs/$d/key.pem" -out "$work/certs/$d/cert.pem" >/dev/null 2>&1
    rid=''; [[ $d != demo.test ]] || rid=$id
    preview_site_config "$d" "$work/docs" "$port" "$rid" > "$work/config/$d.conf"
    preview_tls_site_config "$d" "$work/docs" "$tlsport" "$work/certs" "$rid" > "$work/tls/$d.conf"
done
# Test routing without a fake upstream. Guarantee the socket does not exist in
# the private test directory, so an unavailable PHP backend must fail closed.
sed -i "s|unix:/run/$id/fpm.sock|unix:$work/absent.sock|" "$work/config/demo.test.conf" "$work/tls/demo.test.conf"
nginx -t -c "$work/nginx.conf" -p "$work/"
nginx -c "$work/nginx.conf" -p "$work/" -g 'daemon off;' > "$work/nginx.log" 2>&1 & pid=$!
preview_wait_loopback_listener "$port" 15; preview_wait_loopback_listener "$tlsport" 15
status(){ curl --noproxy '*' -sS --max-time 4 -o /dev/null -w '%{http_code}' -H "Host: $1" -X "$2" "http://127.0.0.1:$port$3"; }
for d in demo.test other.test; do
    curl --noproxy '*' -fsS -H "Host: $d" "http://127.0.0.1:$port/" | cmp - "$work/docs/$d/index.html"
    curl --noproxy '*' -fsS --cacert "$work/certs/$d/cert.pem" --resolve "$d:$tlsport:127.0.0.1" "https://$d:$tlsport/" | cmp - "$work/docs/$d/index.html"
    [[ $(status "$d" GET /secret.php) == 404 ]]
done
[[ $(status demo.test GET /runtime.php) == 502 ]]
[[ $(status demo.test POST /runtime.php) == 403 ]]
[[ $(status other.test GET /runtime.php) == 404 ]]
[[ $(status demo.test GET /runtime.php/extra) == 404 ]]
[[ $(curl --noproxy '*' -sS -o /dev/null -w '%{http_code}' --cacert "$work/certs/demo.test/cert.pem" --resolve "demo.test:$tlsport:127.0.0.1" "https://demo.test:$tlsport/runtime.php") == 502 ]]
echo 'PASS: actual Nginx routes, static compatibility, unavailable upstream failure, PHP CLI, identifier and method boundaries. Live FPM requires Ubuntu/systemd.'
