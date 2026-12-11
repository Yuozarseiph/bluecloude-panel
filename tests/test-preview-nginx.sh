#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
source "$ROOT/panel-agent/drivers/nginx/preview-config.sh"
command -v nginx >/dev/null || { echo 'nginx required for this independent test' >&2; exit 1; }
for name in demo.test sub.demo.test a-1.test; do preview_domain_valid "$name"; done
for name in test .test a..test a.com A.test -a.test a-.test 'a;foo.test' '../a.test' $'a\n.test'; do
 if preview_domain_valid "$name"; then echo "Accepted invalid name: $name" >&2; exit 1; fi
done
work=$(mktemp -d); pid=''; cleanup(){ if [[ -n $pid ]]; then kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; fi; rm -rf -- "$work"; }; trap cleanup EXIT
mkdir "$work/config" "$work/docs" "$work/runtime"
port=$(python3 - <<'PY'
import socket
with socket.socket() as s:
    s.bind(('127.0.0.1',0)); print(s.getsockname()[1])
PY
)
preview_main_config "$work/config" "$work/runtime" "$port" > "$work/nginx.conf"
for d in demo.test other.test; do
 mkdir "$work/docs/$d"; preview_site_html "$d" > "$work/docs/$d/index.html"; preview_site_config "$d" "$work/docs" "$port" > "$work/config/$d.conf"
done
nginx -t -c "$work/nginx.conf" -p "$work/"
nginx -c "$work/nginx.conf" -p "$work/" -g 'daemon off;' > "$work/log" 2>&1 & pid=$!
for i in {1..20}; do if curl --noproxy '*' -fsS --max-time 1 -H 'Host: demo.test' "http://127.0.0.1:$port/" > "$work/out" 2>/dev/null; then break; fi; sleep .1; done
cmp "$work/out" "$work/docs/demo.test/index.html"
curl --noproxy '*' -fsS --max-time 3 -H 'Host: other.test' "http://127.0.0.1:$port/" > "$work/out"; cmp "$work/out" "$work/docs/other.test/index.html"
status(){ curl --noproxy '*' -sS --max-time 3 -o /dev/null -w '%{http_code}' -H "Host: $1" -X "$2" "http://127.0.0.1:$port$3"; }
[[ $(status unknown.test GET /) == 404 ]]
[[ $(status demo.test POST /) == 403 ]]
[[ $(status demo.test GET /.env) == 404 ]]
[[ $(status demo.test GET /secret.php) == 404 ]]
echo 'PASS: actual Nginx serves two isolated static preview roots; rejects unknown host, POST and unsupported paths.'
