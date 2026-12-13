#!/usr/bin/env python3
"""Enable or disable isolated dynamic PHP-FPM hosting for a domain inside an
account's physical Linux home (/home/bcacct-<id>/<relative_root>), governed by
the account's systemd cgroup v2 slice (bluecloude-acct-<id>.slice).
"""
import argparse
import contextlib
import fcntl
import importlib.util
import json
import os
import pathlib
import pwd
import re
import subprocess
import sqlite3
import stat
import tempfile
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PHP_CONF_BASE = pathlib.Path("/etc/bluecloude-php-accounts")
SYSTEMD_DIR = pathlib.Path("/etc/systemd/system")
NGINX_HTTP_DIR = pathlib.Path("/etc/hosting-panel/preview-sites")
NGINX_TLS_DIR = pathlib.Path("/etc/hosting-panel/preview-tls-conf")
TLS_CERT_DIR = pathlib.Path("/etc/hosting-panel/preview-tls")
MOUNT_BASE = pathlib.Path("/var/lib/bluecloude-preview-sites/.account-homes")
DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\.test$")
DATABASE = pathlib.Path("/var/lib/hosting-panel/panel.sqlite3")
LOCK = pathlib.Path("/run/lock/bluecloude-preview-sites.lock")
DOCS = pathlib.Path("/var/lib/bluecloude-preview-sites")
PANEL_DIR = pathlib.Path("/etc/hosting-panel")
PROBE = "/__bluecloude_runtime_check"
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
    return len(segs) <= 8 and all(ROOT_SEG_RE.fullmatch(s) for s in segs)


def checked_dir(path: pathlib.Path) -> None:
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError(f"Unsafe managed directory: {path}")


def checked_file(path: pathlib.Path, limit: int = 32768) -> bytes:
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
            or info.st_mode & 0o022 or info.st_size > limit):
        raise ValueError(f"Unsafe managed file: {path}")
    return path.read_bytes()


@contextlib.contextmanager
def hosting_lock():
    fd = os.open(LOCK, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
            raise ValueError("Unsafe hosting lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if os.path.lexists(DOCS / ".root-batch-pending"):
            raise ValueError("Document root recovery pending")
        yield
    finally:
        os.close(fd)


def verify_owner(account_id: int, domain: str) -> None:
    panel = checked_file(PANEL_DIR / "panel-domain", 256).decode("ascii").strip()
    if not DOMAIN_RE.fullmatch(panel) or domain == panel or domain.endswith("." + panel):
        raise ValueError("Reserved management domain")
    info = DATABASE.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("Unsafe hosting database")
    with sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT 1 FROM hosting_site_owners o JOIN hosting_accounts h ON h.user_id=o.user_id JOIN users u ON u.id=o.user_id WHERE o.domain=? AND o.user_id=? AND u.enabled=1", (domain, account_id)).fetchone()
    if not row:
        raise ValueError("Enabled domain ownership required")


DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def ensure_tenant_directory(home: pathlib.Path, relative: str, uid: int, gid: int, mode: int = 0o750) -> None:
    """Only create a direct child in the root-owned, non-writable home as root.

    Never chown or chmod an existing tenant object. All further traversal and
    creation runs with the tenant UID/GID, using no-follow directory handles.
    A renamed directory cannot redirect a privileged metadata operation.
    """
    if relative != ".logs" and not valid_rel_root(relative):
        raise ValueError("Invalid tenant directory")
    parts = relative.split("/")
    fd = os.open(home, DIRECTORY_FLAGS)
    try:
        info = os.fstat(fd)
        if info.st_uid != 0 or info.st_gid != gid or stat.S_IMODE(info.st_mode) != 0o750 or uid < 1000:
            raise ValueError("Unsafe account home")
        created = False
        try:
            os.mkdir(parts[0], mode=0o700, dir_fd=fd)
            created = True
        except FileExistsError:
            pass
        child_fd = os.open(parts[0], DIRECTORY_FLAGS, dir_fd=fd)
        try:
            if created:
                # The root-owned parent cannot be changed by a tenant. The new
                # directory is still root-owned and private at this point.
                os.fchmod(child_fd, mode)
                os.fchown(child_fd, uid, gid)
            info = os.fstat(child_fd)
            if info.st_uid != uid or info.st_gid != gid or info.st_mode & 0o022:
                raise ValueError("Unsafe tenant directory ownership or permissions")
            if relative == ".logs" and stat.S_IMODE(info.st_mode) != mode:
                raise ValueError("Private logs directory must have mode 0750")
            if info.st_mode & 0o050 != 0o050:
                raise ValueError("Document root requires account-group read/traverse permission")
            if len(parts) == 1:
                return
            pid = os.fork()
            if pid == 0:
                try:
                    os.setgroups([])
                    os.setgid(gid)
                    os.setuid(uid)
                    os.umask(0o027)
                    current = child_fd
                    for segment in parts[1:]:
                        try:
                            os.mkdir(segment, mode=mode, dir_fd=current)
                        except FileExistsError:
                            pass
                        next_fd = os.open(segment, DIRECTORY_FLAGS, dir_fd=current)
                        os.close(current)
                        current = next_fd
                        item = os.fstat(current)
                        if item.st_uid != uid or item.st_gid != gid or item.st_mode & 0o022 or item.st_mode & 0o050 != 0o050:
                            raise ValueError("Unsafe nested tenant directory")
                    os.close(current)
                    os._exit(0)
                except BaseException:
                    os._exit(1)
            _, status = os.waitpid(pid, 0)
            if status != 0:
                raise ValueError("Nested document root is unsafe or inaccessible")
        finally:
            os.close(child_fd)
    finally:
        os.close(fd)


def ensure_bind_mount(account_name: str, home: pathlib.Path) -> pathlib.Path:
    checked_dir(DOCS)
    MOUNT_BASE.mkdir(mode=0o755, exist_ok=True)
    checked_dir(MOUNT_BASE)
    target = MOUNT_BASE / account_name
    target.mkdir(mode=0o755, exist_ok=True)
    checked_dir(target)
    return target


def read_php_settings(account_id: int, db_path: pathlib.Path = DATABASE) -> dict:
    mem_max, tasks_max = 128, 32
    row = None
    if db_path.is_file() and not db_path.is_symlink():
        with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
            acct = db.execute("SELECT memory_max_mb, tasks_max FROM hosting_accounts WHERE user_id=?", (account_id,)).fetchone()
            if acct:
                mem_max, tasks_max = int(acct[0]), int(acct[1])
            has_tbl = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hosting_account_php_settings'").fetchone()
            if has_tbl:
                row = db.execute(
                    "SELECT memory_limit_mb, upload_max_filesize_mb, post_max_size_mb, max_execution_time, pm_max_children, display_errors "
                    "FROM hosting_account_php_settings WHERE user_id=?", (account_id,)
                ).fetchone()
    cap_mem = max(32, min(4096, mem_max))
    cap_children = max(1, min(64, tasks_max // 2))
    if row:
        mem_limit = max(32, min(cap_mem, int(row[0])))
        upload_max = max(1, min(256, int(row[1])))
        post_max = max(upload_max, min(256, int(row[2])))
        exec_time = max(5, min(300, int(row[3])))
        pm_children = max(1, min(cap_children, int(row[4])))
        disp_err = bool(row[5])
    else:
        mem_limit = min(128, cap_mem)
        upload_max = 32
        post_max = 32
        exec_time = 30
        pm_children = min(4, cap_children)
        disp_err = False
    return {
        "memory_limit_mb": mem_limit,
        "upload_max_filesize_mb": upload_max,
        "post_max_size_mb": post_max,
        "max_execution_time": exec_time,
        "pm_max_children": pm_children,
        "display_errors": disp_err,
    }


def render_fpm_config(account_name: str, home: pathlib.Path, settings: dict) -> str:
    disp = "on" if settings["display_errors"] else "off"
    term_timeout = settings["max_execution_time"] + 5
    return f"""[global]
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
pm.max_children = {settings['pm_max_children']}
pm.process_idle_timeout = 15s
pm.max_requests = 200
request_terminate_timeout = {term_timeout}s
clear_env = yes
security.limit_extensions = .php
catch_workers_output = yes
php_admin_flag[display_errors] = {disp}
php_admin_flag[log_errors] = on
php_admin_value[error_log] = {home}/.logs/php-error.log
php_admin_value[open_basedir] = {home}:/tmp
php_admin_value[mysqli.default_socket] = /run/mysqld/mysqld.sock
php_admin_value[pdo_mysql.default_socket] = /run/mysqld/mysqld.sock
php_admin_value[memory_limit] = {settings['memory_limit_mb']}M
php_admin_value[max_execution_time] = {settings['max_execution_time']}
php_admin_value[upload_max_filesize] = {settings['upload_max_filesize_mb']}M
php_admin_value[post_max_size] = {settings['post_max_size_mb']}M
php_admin_value[expose_php] = 0
"""


def write_fpm_config(account_name: str, home: pathlib.Path, db_path: pathlib.Path = DATABASE) -> dict:
    PHP_CONF_BASE.mkdir(mode=0o755, exist_ok=True)
    checked_dir(PHP_CONF_BASE)
    conf_dir = PHP_CONF_BASE / account_name
    conf_dir.mkdir(mode=0o755, exist_ok=True)
    checked_dir(conf_dir)
    pw = pwd.getpwnam(account_name)
    ensure_tenant_directory(home, ".logs", pw.pw_uid, pw.pw_gid)
    account_id = int(account_name.removeprefix("bcacct-"))
    settings = read_php_settings(account_id, db_path)
    fpm_conf = render_fpm_config(account_name, home, settings).encode("utf-8")
    target = conf_dir / "fpm.conf"
    if os.path.lexists(target):
        checked_file(target)
    fd, temp = tempfile.mkstemp(prefix=".bluecloude-fpm-", dir=conf_dir)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(fpm_conf)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
            os.fsync(stream.fileno())
        if os.path.exists("/usr/sbin/php-fpm8.3"):
            # Validate syntax with error_log=/dev/null so php-fpm -t never creates a root-owned log in tenant home.
            test_conf = fpm_conf.replace(f"error_log = {home}/.logs/php-fpm.log\n".encode("utf-8"), b"error_log = /dev/null\n", 1)
            tfd, test_path = tempfile.mkstemp(prefix=".bluecloude-fpm-test-", dir=conf_dir)
            try:
                with os.fdopen(tfd, "wb") as tfh:
                    tfh.write(test_conf)
                run(["/usr/sbin/php-fpm8.3", "-t", "-y", test_path])
            finally:
                if os.path.exists(test_path):
                    os.unlink(test_path)
        os.replace(temp, target)
    finally:
        if os.path.lexists(temp):
            os.unlink(temp)
    return settings


def ensure_nginx_group_dropin(account_name: str) -> None:
    drop_dir = SYSTEMD_DIR / "bluecloude-preview-nginx.service.d"
    drop_dir.mkdir(mode=0o755, exist_ok=True)
    dropin = drop_dir / f"60-home-{account_name}.conf"
    home = pathlib.Path(f"/home/{account_name}")
    target = MOUNT_BASE / account_name
    content = f"[Service]\nSupplementaryGroups={account_name}\nBindReadOnlyPaths={home}:{target}\n"
    checked_dir(drop_dir)
    if not os.path.lexists(dropin) or checked_file(dropin) != content.encode("utf-8"):
        atomic_config(dropin, content.encode("utf-8"))
        run(["systemctl", "daemon-reload"])
        run(["systemctl", "restart", "bluecloude-preview-nginx.service"])


def render_vhosts(account_name: str, domain: str, home: pathlib.Path, mount_target: pathlib.Path, rel_root: str, *, legacy: bool = False) -> tuple[bytes, bytes]:
    nginx_root = mount_target / rel_root
    php_root = home / rel_root
    sock = f"unix:/run/bluecloude-php-{account_name}/fpm.sock"
    cert = TLS_CERT_DIR / domain / "cert.pem"
    key = TLS_CERT_DIR / domain / "key.pem"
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
    if not legacy:
        common_locations = common_locations.replace(
            "    index index.php index.html;\n",
            "    index index.php index.html;\n"
            "    disable_symlinks on;\n"
            "    include /etc/nginx/mime.types;\n"
            "    default_type application/octet-stream;\n"
            "    add_header X-Content-Type-Options nosniff always;\n"
            f"    location = {PROBE} {{ return 204; }}\n",
        )
        # Regex order matters: only the exact lowercase .php suffix executes.
        # Other PHP-family suffixes and common backup suffixes never serve as
        # static files. Do not follow tenant symlinks in Nginx (shared identity).
        common_locations += r"""    location ~* \.(?:php[0-9]*|phtml|phar)(?:[^a-z0-9]|$) { return 404; }
    location ~* (?:~$|\.(?:bak|old|orig|save|swp|sql|ini|log)$) { return 404; }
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
    return http_conf.encode("utf-8"), tls_conf.encode("utf-8")


def atomic_config(path: pathlib.Path, content: bytes) -> None:
    checked_dir(path.parent)
    if os.path.lexists(path):
        checked_file(path)
    fd, temp = tempfile.mkstemp(prefix=".bluecloude-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.lexists(temp):
            os.unlink(temp)


def vhost_paths(domain: str) -> tuple[pathlib.Path, pathlib.Path]:
    if len(domain) > 253 or not DOMAIN_RE.fullmatch(domain):
        raise ValueError("Invalid domain")
    return NGINX_HTTP_DIR / f"{domain}.conf", NGINX_TLS_DIR / f"{domain}.conf"


def dynamic_vhost(domain: str, *, require_hardened: bool = False):
    """Recognize only byte-exact managed vhost pairs, never arbitrary Nginx config."""
    http_path, tls_path = vhost_paths(domain)
    http = checked_file(http_path)
    signature = b"fastcgi_pass unix:/run/bluecloude-php-bcacct-"
    if signature not in http:
        if os.path.lexists(tls_path) and signature in checked_file(tls_path):
            raise ValueError(f"Partially written dynamic vhost: {domain}")
        return None
    tls = checked_file(tls_path)
    match = re.search(rb"^    root /var/lib/bluecloude-preview-sites/\.account-homes/(bcacct-[1-9][0-9]{0,8})/([^;]+);$", http, re.M)
    if not match:
        raise ValueError("Unrecognized dynamic root")
    account, relative = (part.decode("ascii") for part in match.groups())
    if not valid_rel_root(relative):
        raise ValueError("Unrecognized dynamic root")
    args = (account, domain, pathlib.Path("/home") / account, MOUNT_BASE / account, relative)
    modern = render_vhosts(*args)
    old = render_vhosts(*args, legacy=True)
    if (http, tls) == modern:
        return account, relative, True
    if not require_hardened and (http, tls) == old:
        return account, relative, False
    raise ValueError(f"Unknown or partially written dynamic vhost: {domain}")


def load_native_routes():
    # The native worker owns its journal schema and exact vhost rendering.
    # Import lazily: that worker also imports our legacy PHP helpers.
    spec = importlib.util.spec_from_file_location(
        "bluecloude_native_conflict_check", ROOT / "installer" / "managed-domain-request.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_root_conflicts(account: str, domain: str, relative: str) -> None:
    def overlaps(other):
        return relative == other or relative.startswith(other + "/") or other.startswith(relative + "/")
    registry = PANEL_DIR / "managed-domains"
    if os.path.lexists(registry):
        checked_dir(registry)
    native = None
    for path in sorted(NGINX_HTTP_DIR.glob("*.conf")):
        other = path.stem
        if os.path.lexists(registry / other):
            if native is None:
                native = load_native_routes()
            # Native routes carry a different generation-bound probe. Only
            # accept a complete, verified journal pair; never skip drift or
            # a pending operation. The caller holds the shared hosting lock.
            if native.inspect(other) != "managed":
                raise ValueError(f"Unverified native route: {other}")
            record = native.load_record(other)
            if other == domain or f"bcacct-{record['current']['user_id']}" == account:
                raise ValueError("Native managed account; use domain lifecycle instead of legacy PHP conversion")
            continue
        current = dynamic_vhost(other)
        if current and current[0] == account and other != domain and overlaps(current[1]):
            raise ValueError("Document root overlaps another active PHP site")
    markers = DOCS / ".active-roots"
    if os.path.lexists(markers):
        checked_dir(markers)
        for marker in markers.iterdir():
            if marker.name.startswith("."):
                continue
            raw = checked_file(marker, 300).decode("ascii")
            parts = raw.strip().split(" ")
            if len(parts) != 2 or not valid_rel_root(parts[1]):
                raise ValueError("Unsafe static active-root marker")
            if marker.name == domain or (parts[0] == account and overlaps(parts[1])):
                raise ValueError("Static migrated root requires explicit conversion; not overwritten")


def replace_vhosts(changes: list[tuple[pathlib.Path, bytes]]) -> None:
    """Validate complete configuration and roll back all written paths on error."""
    originals = [(path, checked_file(path)) for path, _ in changes]
    try:
        for path, data in changes:
            atomic_config(path, data)
        run(["nginx", "-t", "-q", "-c", "/etc/hosting-panel/preview-nginx.conf"])
        run(["systemctl", "reload", "bluecloude-preview-nginx.service"])
    except BaseException:
        for path, data in originals:
            atomic_config(path, data)
        run(["systemctl", "reload", "bluecloude-preview-nginx.service"])
        raise


def harden_existing() -> None:
    with hosting_lock():
        changes = []
        for path in sorted(NGINX_HTTP_DIR.glob("*.conf")):
            domain = path.stem
            if os.path.lexists(PANEL_DIR / "managed-domains" / domain):
                continue  # native route verified by its independent lifecycle worker
            current = dynamic_vhost(domain)
            if current is None:
                continue
            account, relative, hardened = current
            verify_owner(int(account.split("-")[1]), domain)
            if os.path.lexists(PANEL_DIR / "preview-php-enabled" / domain):
                raise ValueError(f"Conflicting fixed PHP preview marker: {domain}")
            check_root_conflicts(account, domain, relative)
            if not hardened:
                new = render_vhosts(account, domain, pathlib.Path("/home") / account, MOUNT_BASE / account, relative)
                changes.extend(zip(vhost_paths(domain), new))
        if changes:
            replace_vhosts(changes)
        print(f"[php] Hardened {len(changes) // 2} existing dynamic vhost(s).")


def main() -> int:
    if os.geteuid() != 0:
        die("Run as root.")
    if len(sys.argv) == 3 and sys.argv[1] == "--inspect":
        print("dynamic" if dynamic_vhost(sys.argv[2], require_hardened=True) else "static")
        return 0
    if sys.argv[1:] == ["--harden"]:
        harden_existing()
        return 0
    if len(sys.argv) == 3 and sys.argv[1] in ("--apply-settings", "--reload-php"):
        aid = int(sys.argv[2])
        if not 1 <= aid <= 999999999:
            die("Invalid account ID.")
        account_name = f"bcacct-{aid}"
        home = pathlib.Path("/home") / account_name
        svc = f"bluecloude-php-account@{account_name}.service"
        with sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True) as db:
            row = db.execute("SELECT u.enabled FROM hosting_accounts h JOIN users u ON u.id=h.user_id WHERE h.user_id=?", (aid,)).fetchone()
            if not row or not row[0]:
                raise ValueError("Enabled hosting account required")
            has_lc = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hosting_account_lifecycle'").fetchone()
            if has_lc and db.execute("SELECT 1 FROM hosting_account_lifecycle WHERE user_id=? AND phase<>'active'", (aid,)).fetchone():
                raise ValueError("Account lifecycle blocks PHP change")
        applied = False
        if sys.argv[1] == "--apply-settings" and home.is_dir() and not home.is_symlink():
            write_fpm_config(account_name, home)
            applied = True
        restarted = False
        if subprocess.run(["systemctl", "is-active", "--quiet", svc], check=False).returncode == 0:
            run(["systemctl", "restart", svc])
            run(["systemctl", "is-active", "--quiet", svc])
            restarted = True
        print(json.dumps({"account": account_name, "applied": applied, "restarted": restarted}))
        return 0
    parser = argparse.ArgumentParser(description="Enable isolated account PHP-FPM for an owned domain.")
    parser.add_argument("account_id", type=int)
    parser.add_argument("domain")
    parser.add_argument("relative_root", nargs="?", default="public_html")
    args = parser.parse_args()
    if not 1 <= args.account_id <= 999999999 or len(args.domain) > 253 or not DOMAIN_RE.fullmatch(args.domain):
        die("Invalid account or domain.")
    if not valid_rel_root(args.relative_root):
        die("Invalid relative document root.")
    account_name = f"bcacct-{args.account_id}"
    home = pathlib.Path("/home") / account_name
    # The existing provisioner validates the root-owned identity registry and
    # Linux home on EVERY activation. It acquires its own hosting lock.
    run([sys.executable, "-I", str(ROOT / "installer" / "provision-hosting-home.py"), str(args.account_id)])
    with hosting_lock():
        verify_owner(args.account_id, args.domain)
        with sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True) as db:
            has_native = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hosting_managed_domains'").fetchone()
            if has_native and db.execute("SELECT 1 FROM hosting_managed_domains WHERE user_id=? OR domain=?",(args.account_id,args.domain)).fetchone():
                raise ValueError("Native managed account; use domain lifecycle instead of legacy PHP conversion")
        for directory in (NGINX_HTTP_DIR, NGINX_TLS_DIR, TLS_CERT_DIR):
            checked_dir(directory)
        paths = vhost_paths(args.domain)
        old = tuple(checked_file(path) for path in paths)
        current = dynamic_vhost(args.domain)
        if current and current[:2] != (account_name, args.relative_root):
            raise ValueError("Active PHP mapping is immutable; migrate explicitly")
        if os.path.lexists(PANEL_DIR / "preview-php-enabled" / args.domain):
            raise ValueError("Disable the fixed PHP preview before conversion")
        check_root_conflicts(account_name, args.domain, args.relative_root)
        if current is None:
            # Refuse unknown operator configs. Match the exact current managed
            # static templates (no tenant PHP or active-root marker).
            driver = ROOT / "panel-agent/drivers/nginx/preview-config.sh"
            for i, port in enumerate((8080, 8444)):
                code = 'source "$1"; if [[ $3 == 8080 ]]; then preview_site_config "$2" /var/lib/bluecloude-preview-sites 8080; else preview_tls_site_config "$2" /var/lib/bluecloude-preview-sites 8444 /etc/hosting-panel/preview-tls; fi'
                result = subprocess.run(["/bin/bash", "-c", code, "bluecloude", str(driver), args.domain, str(port)], check=True, capture_output=True)
                if old[i] != result.stdout:
                    raise ValueError("Unknown static site configuration; not overwritten")
        pw = pwd.getpwnam(account_name)
        ensure_tenant_directory(home, args.relative_root, pw.pw_uid, pw.pw_gid)
        run([sys.executable, "-I", str(ROOT / "installer" / "apply-account-limits.py"), str(args.account_id)])
        write_fpm_config(account_name, home)
        svc = f"bluecloude-php-account@{account_name}.service"
        slice_unit = f"bluecloude-acct-{args.account_id}.slice"
        svc_drop_dir = SYSTEMD_DIR / f"{svc}.d"
        svc_drop_dir.mkdir(mode=0o755, exist_ok=True)
        atomic_config(svc_drop_dir / "10-account-slice.conf", f"[Service]\nSlice={slice_unit}\n".encode())
        run(["systemctl", "daemon-reload"])
        run(["systemctl", "enable", "--now", svc])
        run(["systemctl", "restart", svc])
        mount_target = ensure_bind_mount(account_name, home)
        ensure_nginx_group_dropin(account_name)
        new = render_vhosts(account_name, args.domain, home, mount_target, args.relative_root)
        replace_vhosts(list(zip(paths, new)))
        print(json.dumps({"account": account_name, "domain": args.domain, "document_root": str(home / args.relative_root), "php_service": svc, "slice": slice_unit, "status": "active"}))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as exc:
        die(str(exc))
