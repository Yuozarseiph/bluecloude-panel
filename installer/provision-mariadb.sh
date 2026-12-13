#!/usr/bin/env bash
# Ubuntu 24.04 loopback-only MariaDB provisioner for hosted databases.
# Separate from the panel's own SQLite storage; never overwrites unmanaged configs.
set -Eeuo pipefail
umask 022
export LC_ALL=C
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail 'Run as root.'
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 && -d /run/systemd/system ]] || fail 'Ubuntu 24.04 with systemd required.'

if [[ ! -x /usr/sbin/mariadbd && ! -x /usr/sbin/mysqld ]]; then
    echo '[mariadb] Installing mariadb-server...'
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends mariadb-server
fi

conf_dir=/etc/mysql/mariadb.conf.d
[[ -d $conf_dir && ! -L $conf_dir ]] || fail "Missing MariaDB config directory: $conf_dir"
conf=$conf_dir/99-bluecloude-loopback.cnf
cat > "$conf.tmp.$$" <<'EOF'
[mysqld]
bind-address = 127.0.0.1
local_infile = 0
EOF
chmod 0644 "$conf.tmp.$$"
mv -Tf "$conf.tmp.$$" "$conf"

systemctl enable --now mariadb.service
systemctl restart mariadb.service
systemctl is-active --quiet mariadb.service || fail 'mariadb.service failed to start.'

listen=$(ss -H -ltn 'sport = :3306' | awk '{print $4}')
[[ $listen == 127.0.0.1:3306 ]] || fail "MariaDB must listen loopback-only on 127.0.0.1:3306 (got: $listen)"

mariadb --no-defaults --protocol=socket --socket=/run/mysqld/mysqld.sock --user=root --batch --skip-column-names -e 'SELECT 1;' | grep -qx '1' || fail 'MariaDB unix_socket health query failed.'
echo '[mariadb] Active and loopback-only on 127.0.0.1:3306 (local_infile=0); local application endpoint: localhost (Unix socket).'
