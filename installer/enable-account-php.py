#!/usr/bin/env python3
"""Enable or disable isolated dynamic PHP-FPM hosting for a domain inside an
account's physical Linux home (/home/bcacct-<id>/<relative_root>), governed by
the account's systemd cgroup v2 slice (bluecloude-acct-<id>.slice).
"""
import argparse
import json
import os
import pathlib
import pwd
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PHP_CONF_BASE = pathlib.Path("/etc/bluecloude-php-accounts")
SYSTEMD_DIR = pathlib.Path("/etc/systemd/system")
NGINX_HTTP_DIR = pathlib.Path("/etc/hosting-panel/preview-sites")
NGINX_TLS_DIR = pathlib.Path("/etc/hosting-panel/preview-tls-conf")
TLS_CERT_DIR = pathlib.Path("/etc/hosting-panel/preview-tls")
MOUNT_BASE = pathlib.Path("/var/lib/bluecloude-preview-sites/.account-homes")
DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\.test$")
ROOT_SEG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}[a-z0-9]$|^[a-z0-9]$")


def die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    raise SystemExit(1)


def run(cmd: list[str]) -> None:
    res = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if res.returncode != 0:
        die(f"Command failed ({' '.join(cmd)}): {res.stderr.strip() or res.stdout.strip()}")


def valid_rel_root(rel: str) -> bool:
    if not rel or len(rel) > 240:
        return False
    segs = rel.split("/")
    return len(segs) <= 8 and all(ROOT_SEG_RE.match(s) for s in segs)


def ensure_bind_mount(account_name: str, home: pathlib.Path) -> pathlib.Path:
    MOUNT_BASE.mkdir(mode=0o755, exist_ok=True)
    target = MOUNT_BASE / account_name
    target.mkdir(mode=0o755, exist_ok=True)
    chk = subprocess.run(["mountpoint", "-q", str(target)], check=False)
    if chk.returncode != 0:
        run(["mount", "--bind", str(home), str(target)])
    return target


def write_fpm_config(account_name: str, home: pathlib.Path) -> None:
    conf_dir = PHP_CONF_BASE / account_name
    conf_dir.mkdir(parents=True, mode=0o755, exist_ok=True)
    logs_dir = home / ".logs"
    pw = pwd.getpwnam(account_name)
    logs_dir.mkdir(mode=0o750, exist_ok=True)
    os.chown(logs_dir, pw.pw_uid, pw.pw_gid)
    os.chmod(logs_dir, 0o750)

    fpm_conf = f"""[global]
pid = /run/bluecloude-php-{account_name}/fpm.pid
error_log = {home}/.logs/php-fpm.log
daemonize = no
log_limit = 2048

[{account_name}]
user = {account_name}
group = {account_name}
listen = /run/bluecloude-php-{account_name}/fpm.sock
listen.mode = 0660
listen.acl_users = www-data
pm = ondemand
pm.max_children = 4
pm.process_idle_timeout = 15s
pm.max_requests = 200
request_terminate_timeout = 30s
clear_env = yes
security.limit_extensions = .php
catch_workers_output = yes
php_admin_flag[display_errors] = off
php_admin_flag[log_errors] = on
php_admin_value[error_log] = {home}/.logs/php-error.log
php_admin_value[open_basedir] = {home}:/tmp
php_admin_value[memory_limit] = 128M
php_admin_value[max_execution_time] = 30
php_admin_value[upload_max_filesize] = 32M
php_admin_value[post_max_size] = 32M
php_admin_value[expose_php] = 0
"""
    (conf_dir / "fpm.conf").write_text(fpm_conf, encoding="utf-8")
    os.chmod(conf_dir / "fpm.conf", 0o644)


def ensure_nginx_group_dropin(account_name: str) -> None:
    drop_dir = SYSTEMD_DIR / "bluecloude-preview-nginx.service.d"
    drop_dir.mkdir(mode=0o755, exist_ok=True)
    dropin = drop_dir / f"60-home-{account_name}.conf"
    content = f"[Service]\nSupplementaryGroups={account_name}\n"
    if not dropin.is_file() or dropin.read_text(encoding="utf-8") != content:
        dropin.write_text(content, encoding="utf-8")
        os.chmod(dropin, 0o644)
        run(["systemctl", "daemon-reload"])
        run(["systemctl", "restart", "bluecloude-preview-nginx.service"])


def write_nginx_vhosts(account_name: str, domain: str, home: pathlib.Path, mount_target: pathlib.Path, rel_root: str) -> None:
    nginx_root = mount_target / rel_root
    php_root = home / rel_root
    sock = f"unix:/run/bluecloude-php-{account_name}/fpm.sock"
    cert = TLS_CERT_DIR / domain / "cert.pem"
    key = TLS_CERT_DIR / domain / "key.pem"
    if not cert.is_file() or not key.is_file():
        die(f"Missing TLS certificate for {domain}; create the site first.")

    common_locations = f"""    root {nginx_root};
    index index.php index.html;
    client_max_body_size 32m;

    location ~ /\\. {{
        deny all;
        return 404;
    }}

    location / {{
        try_files $uri $uri/ /index.php?$args;
    }}

    location ~ \\.php$ {{
        try_files $uri =404;
        include /etc/nginx/fastcgi_params;
        fastcgi_param SCRIPT_FILENAME {php_root}$fastcgi_script_name;
        fastcgi_param DOCUMENT_ROOT {php_root};
        fastcgi_pass {sock};
    }}
"""
    http_conf = f"""server {{
    listen 127.0.0.1:8080;
    server_name {domain};
{common_locations}}}
"""
    tls_conf = f"""server {{
    listen 127.0.0.1:8444 ssl;
    server_name {domain};
    ssl_certificate {cert};
    ssl_certificate_key {key};
    ssl_protocols TLSv1.2 TLSv1.3;
{common_locations}}}
"""
    (NGINX_HTTP_DIR / f"{domain}.conf").write_text(http_conf, encoding="utf-8")
    os.chmod(NGINX_HTTP_DIR / f"{domain}.conf", 0o644)
    (NGINX_TLS_DIR / f"{domain}.conf").write_text(tls_conf, encoding="utf-8")
    os.chmod(NGINX_TLS_DIR / f"{domain}.conf", 0o644)


def main() -> int:
    if os.geteuid() != 0:
        die("Run as root.")
    parser = argparse.ArgumentParser(description="Enable dynamic isolated PHP-FPM for an account domain.")
    parser.add_argument("account_id", type=int)
    parser.add_argument("domain")
    parser.add_argument("relative_root", nargs="?", default="public_html")
    args = parser.parse_args()

    if args.account_id < 1 or args.account_id > 999999999:
        die("Invalid account ID.")
    if not DOMAIN_RE.match(args.domain):
        die(f"Invalid domain: {args.domain}")
    if not valid_rel_root(args.relative_root):
        die(f"Invalid relative document root: {args.relative_root}")

    account_name = f"bcacct-{args.account_id}"
    home = pathlib.Path("/home") / account_name
    if not home.is_dir() or home.is_symlink():
        run([sys.executable, "-I", str(ROOT / "installer" / "provision-hosting-home.py"), str(args.account_id)])
    run([sys.executable, "-I", str(ROOT / "installer" / "apply-account-limits.py"), str(args.account_id)])

    pw = pwd.getpwnam(account_name)
    docroot = home / args.relative_root
    docroot.mkdir(parents=True, mode=0o750, exist_ok=True)
    # Ensure parent directories under home are traversable by account group
    cur = docroot
    while cur != home:
        os.chown(cur, pw.pw_uid, pw.pw_gid)
        os.chmod(cur, 0o750)
        cur = cur.parent

    write_fpm_config(account_name, home)

    svc = f"bluecloude-php-account@{account_name}.service"
    slice_unit = f"bluecloude-acct-{args.account_id}.slice"
    svc_drop_dir = SYSTEMD_DIR / f"{svc}.d"
    svc_drop_dir.mkdir(mode=0o755, exist_ok=True)
    dropin = svc_drop_dir / "10-account-slice.conf"
    dropin.write_text(f"[Service]\nSlice={slice_unit}\n", encoding="utf-8")
    os.chmod(dropin, 0o644)

    run(["systemctl", "daemon-reload"])
    run(["systemctl", "enable", "--now", svc])
    run(["systemctl", "restart", svc])

    mount_target = ensure_bind_mount(account_name, home)
    ensure_nginx_group_dropin(account_name)
    write_nginx_vhosts(account_name, args.domain, home, mount_target, args.relative_root)
    run(["nginx", "-t", "-q", "-c", "/etc/hosting-panel/preview-nginx.conf"])
    run(["systemctl", "reload", "bluecloude-preview-nginx.service"])

    print(
        json.dumps(
            {
                "account": account_name,
                "domain": args.domain,
                "document_root": str(docroot),
                "php_service": svc,
                "slice": slice_unit,
                "status": "active",
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
