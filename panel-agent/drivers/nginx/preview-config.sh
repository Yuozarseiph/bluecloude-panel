#!/usr/bin/env bash
# Static preview templates. The operator script supplies fixed, trusted paths.
preview_domain_valid() {
    local domain=$1 label
    local -a labels
    [[ ${#domain} -le 253 && $domain == *.test && $domain != *..* && $domain != .* ]] || return 1
    [[ $domain =~ ^[a-z0-9.-]+$ ]] || return 1
    IFS=. read -r -a labels <<< "$domain"
    for label in "${labels[@]}"; do
        [[ $label =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] || return 1
    done
}
preview_main_config() {
    local config_dir=$1 runtime=$2 port=$3 tls_config_dir=${4:-}
    local tls_include=''
    if [[ -n $tls_config_dir ]]; then tls_include="    include $tls_config_dir/*.conf;"; fi
    cat <<NGINX
worker_processes 1;
pid $runtime/nginx.pid;
error_log stderr warn;
events { worker_connections 128; }
http {
    default_type text/html;
    access_log off;
    server_tokens off;
    client_max_body_size 1k;
    client_body_temp_path $runtime/client;
    proxy_temp_path $runtime/proxy;
    fastcgi_temp_path $runtime/fastcgi;
    uwsgi_temp_path $runtime/uwsgi;
    scgi_temp_path $runtime/scgi;
    server {
        listen 127.0.0.1:$port default_server;
        server_name _;
        return 404;
    }
    include $config_dir/*.conf;
${tls_include:+$tls_include
}}
NGINX
}
# Resolve managed document roots using the operator-published map.
preview_document_root() {
    local domain=$1 base=$2 marker identity relative part mounted
    preview_domain_valid "$domain" || return 1
    marker=$base/.active-roots/$domain
    if [[ $base != /var/lib/bluecloude-preview-sites || ( ! -e $marker && ! -L $marker ) ]]; then
        printf '%s/%s\n' "$base" "$domain"
        return
    fi
    [[ -f $marker && ! -L $marker && $(stat -c '%u:%g:%a:%h' "$marker") == 0:0:644:1 ]] || return 1
    local -a lines parts
    mapfile -t lines < "$marker"
    (( ${#lines[@]} == 1 )) || return 1
    [[ ${lines[0]} =~ ^(bcacct-[1-9][0-9]{0,18})\ ([a-z0-9][a-z0-9._/-]{0,252})$ ]] || return 1
    identity=${BASH_REMATCH[1]}; relative=${BASH_REMATCH[2]}
    [[ $relative != */ && $relative != *//* ]] || return 1
    IFS=/ read -r -a parts <<< "$relative"
    (( ${#parts[@]} <= 8 )) || return 1
    for part in "${parts[@]}"; do [[ $part =~ ^[a-z0-9][a-z0-9._-]*$ ]] || return 1; done
    mounted=$base/.account-homes/$identity
    mountpoint -q "$mounted" || return 1
    printf '%s/%s\n' "$mounted" "$relative"
}
preview_site_config() {
    local domain=$1 root=$2 port=$3 php_id=${4:-} php_location="" legacy=${5:-} static_location="" csp document_root
    document_root=$(preview_document_root "$domain" "$root") || return 1
    if [[ -n $php_id ]]; then
        [[ $php_id == "$(preview_php_id "$domain")" ]] || return 1
        php_location=$(preview_php_location "$php_id") || return 1
    fi
    csp="default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
    if [[ $legacy != legacy ]]; then
        csp="default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        static_location=$(cat <<'STATIC'
    location ~ "^/(?:[A-Za-z0-9][A-Za-z0-9._-]*/)*[A-Za-z0-9][A-Za-z0-9._-]*[.](?:html|css|js|png|jpg|jpeg|gif|webp|ico|svg|woff|woff2|txt)$" {
        limit_except GET { deny all; }
        types { text/html html; text/css css; application/javascript js; image/png png; image/jpeg jpg jpeg; image/gif gif; image/webp webp; image/x-icon ico; image/svg+xml svg; font/woff woff; font/woff2 woff2; text/plain txt; }
        try_files $uri =404;
    }
STATIC
)
    fi
    cat <<NGINX
server {
    listen 127.0.0.1:$port;
    server_name $domain;
    root $document_root;
    disable_symlinks on;
    add_header X-Content-Type-Options nosniff always;
    add_header Content-Security-Policy "$csp" always;
    location = / { limit_except GET { deny all; } try_files /index.html =404; }
    location = /index.html { limit_except GET { deny all; } try_files \$uri =404; }
${php_location:+$php_location
}${static_location:+$static_location
}    location / { return 404; }
}
NGINX
}
preview_site_html() {
    local domain=$1
    preview_domain_valid "$domain" || return 1
    cat <<HTML
<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>$domain | BlueCloude</title><style>body{margin:0;background:#262624;color:#ecebe6;font:16px system-ui;min-height:100vh;display:grid;place-items:center}main{max-width:640px;margin:24px;padding:36px;border:1px solid #43423e;border-radius:16px;background:#30302e}small{color:#83d58a}h1{color:#6c9cff;overflow-wrap:anywhere}p{line-height:1.6;color:#c5c4ba}</style><main><small>STATIC HOSTING PREVIEW · NGINX</small><h1>$domain</h1><p>This website is served by the BlueCloude loopback Nginx preview. The management panel remains independent.</p></main></html>
HTML
}

# TLS is a separate include directory so the HTTP inventory remains unchanged.
preview_tls_default_config() {
    local port=$1
    cat <<NGINX
server {
    listen 127.0.0.1:$port ssl default_server;
    server_name _;
    ssl_reject_handshake on;
    return 404;
}
NGINX
}
preview_tls_site_config() {
    local domain=$1 root=$2 port=$3 cert_dir=$4 php_id=${5:-} legacy=${6:-}
    preview_domain_valid "$domain" || return 1
    preview_site_config "$domain" "$root" "$port" "$php_id" "$legacy" | sed "s|listen 127.0.0.1:$port;|listen 127.0.0.1:$port ssl;\\n    ssl_certificate $cert_dir/$domain/cert.pem;\\n    ssl_certificate_key $cert_dir/$domain/key.pem;\\n    ssl_protocols TLSv1.2 TLSv1.3;|"
}

# Type=simple and asynchronous reload do not guarantee readiness.
# Never accept a wildcard or foreign address while waiting for a local listener.
preview_wait_loopback_listener() {
    local port=$1 timeout=${2:-15} rows addresses address start=$SECONDS
    [[ $port =~ ^[0-9]{1,5}$ && $timeout =~ ^[0-9]{1,3}$ ]] || return 1
    while :; do
        if ! rows=$(ss -H -ltn "sport = :$port"); then
            printf 'ERROR: Cannot inspect TCP listener on port %s.\n' "$port" >&2
            return 1
        fi
        addresses=$(printf '%s\n' "$rows" | awk 'NF {print $4}')
        if [[ -n $addresses ]]; then
            while IFS= read -r address; do
                if [[ $address != "127.0.0.1:$port" ]]; then
                    printf 'ERROR: Unexpected listener on port %s: %s\n' "$port" "$address" >&2
                    return 1
                fi
            done <<< "$addresses"
            return 0
        fi
        if (( SECONDS - start >= timeout )); then
            printf 'ERROR: No loopback listener on port %s after %s seconds.\n' "$port" "$timeout" >&2
            return 1
        fi
        sleep 0.25
    done
}

preview_wait_default_http() {
    local port=$1 timeout=${2:-15} code start=$SECONDS
    while :; do
        if code=$(curl --noproxy '*' -sS --max-time 2 -o /dev/null -w '%{http_code}' -H 'Host: unconfigured.invalid' "http://127.0.0.1:$port/" 2>/dev/null); then
            if [[ $code == 404 ]]; then return 0; fi
            printf 'ERROR: Unexpected default HTTP host response: %s\n' "$code" >&2
            return 1
        fi
        if (( SECONDS - start >= timeout )); then
            printf 'ERROR: Default HTTP host did not become ready on port %s.\n' "$port" >&2
            return 1
        fi
        sleep 0.25
    done
}

preview_service_diagnostics() {
    local service=$1
    systemctl status "$service" --no-pager -l >&2 || true
    journalctl -u "$service" -n 35 --no-pager >&2 || true
    ss -ltnp 'sport = :8080 or sport = :8444' >&2 || true
}

# A deterministic, bounded system account and instance identifier. The domain
# is never embedded in a shell command, unit name or FPM socket path directly.
preview_php_id() {
    preview_domain_valid "$1" || return 1
    local digest
    digest=$(printf '%s' "$1" | sha256sum) || return 1
    printf 'bcphp-%s\n' "${digest:0:20}"
}

# A root-owned marker is the sole source of truth for enabled PHP routes.
# Missing marker is static-only; malformed or unexpected paths fail closed.
preview_php_registered() {
    local domain=$1 registry=$2 marker expected
    expected=$(preview_php_id "$domain") || return 1
    if [[ ! -e $registry && ! -L $registry ]]; then return 0; fi
    [[ -d $registry && ! -L $registry && $(stat -c '%u:%g:%a' "$registry") == 0:0:755 ]] || return 1
    marker=$registry/$domain
    if [[ ! -e $marker && ! -L $marker ]]; then return 0; fi
    [[ -f $marker && ! -L $marker && $(stat -c '%u:%g:%a:%h' "$marker") == 0:0:644:1 && $(stat -c '%s' "$marker") == 27 ]] || return 1
    [[ $(cat "$marker") == "$expected" ]] || return 1
    printf '%s\n' "$expected"
}

preview_php_location() {
    local id=$1
    [[ $id =~ ^bcphp-[a-f0-9]{20}$ ]] || return 1
    cat <<NGINX
    location = /runtime.php {
        limit_except GET { deny all; }
        fastcgi_pass unix:/run/$id/fpm.sock;
        fastcgi_pass_request_headers off;
        fastcgi_pass_request_body off;
        fastcgi_connect_timeout 3s;
        fastcgi_read_timeout 12s;
        fastcgi_param SCRIPT_FILENAME /var/lib/bluecloude-php-preview/$id/runtime.php;
        fastcgi_param SCRIPT_NAME /runtime.php;
        fastcgi_param REQUEST_METHOD \$request_method;
        fastcgi_param REQUEST_URI /runtime.php;
        fastcgi_param SERVER_PROTOCOL \$server_protocol;
        fastcgi_param QUERY_STRING "";
        fastcgi_param CONTENT_LENGTH "";
        fastcgi_param REDIRECT_STATUS 200;
    }
NGINX
}
