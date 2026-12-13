#!/usr/bin/env bash
# Provision an isolated, loopback-only phpMyAdmin instance on 127.0.0.1:8445.
set -Eeuo pipefail
umask 022
export LC_ALL=C
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail 'Run as root.'
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 && -d /run/systemd/system ]] || fail 'Ubuntu 24.04 with systemd required.'

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
[[ -x /usr/sbin/php-fpm8.3 ]] || fail "PHP-FPM missing; provision the managed PHP runtime before phpMyAdmin."

if ! dpkg -s phpmyadmin >/dev/null 2>&1; then
    echo '[phpmyadmin] Installing phpmyadmin package...'
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends phpmyadmin
fi

if ! id -u bluecloude-pma >/dev/null 2>&1; then
    useradd --system --user-group --home-dir /var/lib/bluecloude-phpmyadmin --no-create-home --shell /usr/sbin/nologin bluecloude-pma
fi

install -d -m 0755 /var/lib/bluecloude-phpmyadmin /etc/bluecloude-phpmyadmin
install -d -m 0700 -o bluecloude-pma -g bluecloude-pma /var/lib/bluecloude-phpmyadmin/tmp
install -d -m 0750 -o root -g www-data /etc/bluecloude-phpmyadmin/tls

if [[ ! -f /etc/bluecloude-phpmyadmin/tls/cert.pem || ! -f /etc/bluecloude-phpmyadmin/tls/key.pem ]]; then
    openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
        -subj '/CN=localhost' \
        -addext 'subjectAltName=IP:127.0.0.1,DNS:localhost' \
        -keyout /etc/bluecloude-phpmyadmin/tls/key.pem \
        -out /etc/bluecloude-phpmyadmin/tls/cert.pem >/dev/null 2>&1
    chown root:www-data /etc/bluecloude-phpmyadmin/tls/key.pem /etc/bluecloude-phpmyadmin/tls/cert.pem
    chmod 0640 /etc/bluecloude-phpmyadmin/tls/key.pem
    chmod 0644 /etc/bluecloude-phpmyadmin/tls/cert.pem
fi

if [[ ! -f /etc/bluecloude-phpmyadmin/blowfish.secret ]]; then
    openssl rand -hex 16 > /etc/bluecloude-phpmyadmin/blowfish.secret
    chmod 0600 /etc/bluecloude-phpmyadmin/blowfish.secret
fi
SECRET=$(cat /etc/bluecloude-phpmyadmin/blowfish.secret)

cat >/etc/bluecloude-phpmyadmin/config.inc.php <<PHP
<?php
\$cfg['blowfish_secret'] = '${SECRET}';
\$i = 1;
\$cfg['Servers'][\$i]['auth_type'] = 'cookie';
\$cfg['Servers'][\$i]['host'] = 'localhost';
\$cfg['Servers'][\$i]['socket'] = '/run/mysqld/mysqld.sock';
\$cfg['Servers'][\$i]['AllowNoPassword'] = false;
\$cfg['Servers'][\$i]['AllowRoot'] = false;
\$cfg['LoginCookieValidity'] = 1800;
\$cfg['VersionCheck'] = false;
\$cfg['TempDir'] = '/var/lib/bluecloude-phpmyadmin/tmp';
PHP
chown root:bluecloude-pma /etc/bluecloude-phpmyadmin/config.inc.php
chmod 0640 /etc/bluecloude-phpmyadmin/config.inc.php

if [[ -d /etc/phpmyadmin/conf.d ]]; then
    cp /etc/bluecloude-phpmyadmin/config.inc.php /etc/phpmyadmin/conf.d/99-bluecloude.php
    chown root:bluecloude-pma /etc/phpmyadmin/conf.d/99-bluecloude.php
    chmod 0640 /etc/phpmyadmin/conf.d/99-bluecloude.php
fi

cat >/etc/bluecloude-phpmyadmin/fpm.conf <<'FPM'
[global]
pid = /run/bluecloude-phpmyadmin/fpm.pid
error_log = /var/lib/bluecloude-phpmyadmin/tmp/php-fpm.log
daemonize = no
log_limit = 2048

[bluecloude-pma]
user = bluecloude-pma
group = bluecloude-pma
listen = /run/bluecloude-phpmyadmin/fpm.sock
listen.mode = 0660
listen.acl_users = www-data
pm = ondemand
pm.max_children = 4
pm.process_idle_timeout = 15s
pm.max_requests = 200
clear_env = yes
security.limit_extensions = .php
php_admin_value[open_basedir] = /usr/share/phpmyadmin:/etc/phpmyadmin:/etc/bluecloude-phpmyadmin:/var/lib/bluecloude-phpmyadmin/tmp:/usr/share/php:/tmp
php_admin_value[mysqli.default_socket] = /run/mysqld/mysqld.sock
php_admin_value[pdo_mysql.default_socket] = /run/mysqld/mysqld.sock
php_admin_value[expose_php] = 0
FPM
chmod 0644 /etc/bluecloude-phpmyadmin/fpm.conf

install -m 0644 "$ROOT/installer/systemd/bluecloude-phpmyadmin.service" /etc/systemd/system/bluecloude-phpmyadmin.service
systemctl daemon-reload
systemctl reset-failed bluecloude-phpmyadmin.service >/dev/null 2>&1 || true
systemctl enable --now bluecloude-phpmyadmin.service
systemctl restart bluecloude-phpmyadmin.service

rm -f /etc/hosting-panel/preview-tls-conf/phpmyadmin.conf

cat >/etc/bluecloude-phpmyadmin/nginx.conf <<'NGINX'
user www-data;
worker_processes 1;
pid /run/bluecloude-phpmyadmin-nginx.pid;
error_log /var/log/nginx/phpmyadmin-error.log warn;

events {
    worker_connections 128;
}

http {
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    access_log off;

    server {
        listen 127.0.0.1:8445 ssl;
        server_name _;
        ssl_certificate /etc/bluecloude-phpmyadmin/tls/cert.pem;
        ssl_certificate_key /etc/bluecloude-phpmyadmin/tls/key.pem;
        ssl_protocols TLSv1.2 TLSv1.3;
        root /usr/share/phpmyadmin;
        index index.php;
        client_max_body_size 16m;

        location ~ /\. {
            deny all;
            return 404;
        }

        location / {
            try_files $uri $uri/ =404;
        }

        location ~ \.php$ {
            try_files $uri =404;
            include /etc/nginx/fastcgi_params;
            fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
            fastcgi_pass unix:/run/bluecloude-phpmyadmin/fpm.sock;
        }
    }
}
NGINX
chmod 0644 /etc/bluecloude-phpmyadmin/nginx.conf
nginx -t -c /etc/bluecloude-phpmyadmin/nginx.conf >/dev/null

cat >/etc/systemd/system/bluecloude-phpmyadmin-nginx.service <<'UNIT'
[Unit]
Description=BlueCloude isolated phpMyAdmin loopback HTTPS proxy
After=network.target bluecloude-phpmyadmin.service

[Service]
Type=simple
ExecStart=/usr/sbin/nginx -c /etc/bluecloude-phpmyadmin/nginx.conf -g "daemon off;"
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
UNIT
chmod 0644 /etc/systemd/system/bluecloude-phpmyadmin-nginx.service
systemctl daemon-reload
systemctl enable --now bluecloude-phpmyadmin-nginx.service
systemctl restart bluecloude-phpmyadmin-nginx.service
sleep 1
curl --noproxy '*' -fsS --cacert /etc/bluecloude-phpmyadmin/tls/cert.pem https://127.0.0.1:8445/ | grep -qi 'phpMyAdmin'
echo '[phpmyadmin] Active and loopback-only on https://127.0.0.1:8445/ (AllowRoot=false, cookie auth).'
