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
    local config_dir=$1 runtime=$2 port=$3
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
}
NGINX
}
preview_site_config() {
    local domain=$1 root=$2 port=$3
    preview_domain_valid "$domain" || return 1
    cat <<NGINX
server {
    listen 127.0.0.1:$port;
    server_name $domain;
    root $root/$domain;
    disable_symlinks on;
    add_header X-Content-Type-Options nosniff always;
    add_header Content-Security-Policy "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'" always;
    location = / { limit_except GET { deny all; } try_files /index.html =404; }
    location = /index.html { limit_except GET { deny all; } try_files \$uri =404; }
    location / { return 404; }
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
