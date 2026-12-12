#!/usr/bin/python3
"""Native domain lifecycle. Only the API may request a recorded generation.
A root-owned journal is written before modifying either Nginx vhost. A retry
reconciles an interrupted pair, never adopts an unrelated operator config.
Tenant content is neither read nor changed by root (except safe mkdir helper).
"""
import contextlib
import grp
import hashlib
import importlib.util
import json
import os
import pathlib
import pwd
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

spec = importlib.util.spec_from_file_location("bluecloude_php", pathlib.Path(__file__).with_name("enable-account-php.py"))
php = importlib.util.module_from_spec(spec)
spec.loader.exec_module(php)
REGISTRY = php.PANEL_DIR / "managed-domains"
PROBE = php.PROBE


def valid_domain(domain):
    return isinstance(domain, str) and len(domain) <= 253 and php.DOMAIN_RE.fullmatch(domain)


def validate(value, domain):
    if (not isinstance(value, dict) or set(value) != {"domain", "user_id", "relative_root", "mode", "suspended"}
            or value["domain"] != domain or not valid_domain(domain)
            or type(value["user_id"]) is not int or not 1 <= value["user_id"] <= 999999999
            or not isinstance(value["relative_root"], str) or not php.valid_rel_root(value["relative_root"])
            or value["mode"] not in ("static", "php") or type(value["suspended"]) is not bool):
        raise ValueError("Invalid managed route")
    return value


def fsync_dir(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def put(path, data):
    php.atomic_config(path, data)
    fsync_dir(path.parent)


def remove(path):
    if os.path.lexists(path):
        php.checked_file(path)
        path.unlink()
        fsync_dir(path.parent)


def load_record(domain):
    if not valid_domain(domain):
        raise ValueError("Invalid domain")
    if not os.path.lexists(REGISTRY):
        return None
    php.checked_dir(REGISTRY)
    path = REGISTRY / domain
    if not os.path.lexists(path):
        return None
    row = json.loads(php.checked_file(path, 4096))
    if (not isinstance(row, dict) or set(row) != {"generation", "current", "next", "pending"}
            or type(row["generation"]) is not int or not 1 <= row["generation"] <= 2147483647
            or type(row["pending"]) is not bool):
        raise ValueError("Unsafe managed route journal")
    for key in ("current", "next"):
        if row[key] is not None:
            validate(row[key], domain)
    if not row["pending"] and (row["current"] is None or row["next"] is not None):
        raise ValueError("Invalid active route journal")
    return row


def store_record(domain, record):
    REGISTRY.mkdir(mode=0o755, exist_ok=True)
    php.checked_dir(REGISTRY)
    put(REGISTRY / domain, (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii"))


def route_id(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode("ascii")).hexdigest()


def probe_location(value):
    return f'    location = {PROBE} {{ add_header X-BlueCloude-Route "{route_id(value)}" always; return 204; }}\n'


def render(value):
    if value is None:
        return (None, None)
    domain = value["domain"]
    validate(value, domain)
    account = f'bcacct-{value["user_id"]}'
    home = pathlib.Path("/home") / account
    target = php.MOUNT_BASE / account
    if value["mode"] == "php" and not value["suspended"]:
        original=f"    location = {PROBE} {{ return 204; }}\n".encode()
        pair=php.render_vhosts(account, domain, home, target, value["relative_root"])
        if any(data.count(original)!=1 for data in pair):raise ValueError("Missing fixed PHP probe")
        return tuple(data.replace(original,probe_location(value).encode()) for data in pair)
    common = probe_location(value)
    if value["suspended"]:
        common += "    location / { return 503; }\n"
    else:
        common += f"    root {target / value['relative_root']};\n    disable_symlinks on;\n    index index.html;\n    include /etc/nginx/mime.types;\n    default_type application/octet-stream;\n    add_header X-Content-Type-Options nosniff always;\n"
        # Static native sites are deliberately extension allowlisted. Never
        # publish PHP, hidden files, SQL dumps or arbitrary text configs.
        common += r'''    location ~ /\. { return 404; }
    location = / { limit_except GET { deny all; } try_files /index.html =404; }
    location ~* "^/(?:[A-Za-z0-9][A-Za-z0-9._-]*/)*[A-Za-z0-9][A-Za-z0-9._-]*\.(?:html|css|js|png|jpg|jpeg|gif|webp|ico|svg|woff|woff2|avif|pdf|mp4|webm)$" {
        limit_except GET { deny all; }
        try_files $uri =404;
    }
    location / { return 404; }
'''
    cert = php.TLS_CERT_DIR / domain
    return (f"server {{\n    listen 127.0.0.1:8080;\n    server_name {domain};\n{common}}}\n".encode(),
            (f"server {{\n    listen 127.0.0.1:8444 ssl;\n    server_name {domain};\n    ssl_certificate {cert}/cert.pem;\n    ssl_certificate_key {cert}/key.pem;\n    ssl_protocols TLSv1.2 TLSv1.3;\n{common}}}\n").encode())


def pair(domain):
    return tuple(php.checked_file(p) if os.path.lexists(p) else None for p in php.vhost_paths(domain))


def inspect(domain):
    record = load_record(domain)
    if record is None:
        return "legacy"
    if record["pending"]:
        raise ValueError(f"Managed route recovery pending: {domain}")
    if pair(domain) != render(record["current"]):
        raise ValueError(f"Managed route differs from its manifest: {domain}")
    return "managed"


def desired_from_db(domain, generation):
    info = php.DATABASE.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("Unsafe database")
    with contextlib.closing(sqlite3.connect(php.DATABASE.as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT m.user_id,m.relative_root,m.mode,m.suspended,m.operation,m.generation,m.state,u.enabled,EXISTS(SELECT 1 FROM hosting_account_resume_domains r JOIN hosting_account_lifecycle l ON l.user_id=r.user_id WHERE r.domain=m.domain AND r.user_id=m.user_id AND l.phase='resuming') FROM hosting_managed_domains m JOIN hosting_site_owners o ON o.domain=m.domain AND o.user_id=m.user_id JOIN users u ON u.id=m.user_id JOIN hosting_accounts h ON h.user_id=m.user_id WHERE m.domain=?", (domain,)).fetchone()
    if row is None or row[5] != generation or row[6] != "pending" or row[4] not in ("apply", "delete"):
        raise ValueError("No matching pending domain generation")
    if row[4] == "delete":
        return None, row[0]
    if not row[7] and not row[3] and not row[8]:
        raise ValueError("Disabled hosting account")
    return validate(dict(domain=domain, user_id=row[0], relative_root=row[1], mode=row[2], suspended=bool(row[3])), domain), row[0]


def run(*args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20).stdout


def ensure_certificate(domain):
    base = php.TLS_CERT_DIR
    php.checked_dir(base)
    dest = base / domain
    group = grp.getgrnam("www-data").gr_gid
    if not os.path.lexists(dest):
        with tempfile.TemporaryDirectory(prefix=".managed-cert-", dir=base) as stage:
            stage = pathlib.Path(stage)
            run("openssl", "req", "-x509", "-newkey", "rsa:3072", "-sha256", "-nodes", "-days", "365", "-subj", "/CN=BlueCloude local hosting", "-addext", f"subjectAltName=DNS:{domain}", "-addext", "basicConstraints=critical,CA:FALSE", "-addext", "extendedKeyUsage=serverAuth", "-keyout", str(stage/"key.pem"), "-out", str(stage/"cert.pem"))
            for f, mode in (("key.pem", 0o640), ("cert.pem", 0o644)):
                os.chown(stage/f, 0, group if f=="key.pem" else 0)
                os.chmod(stage/f, mode)
            os.chown(stage, 0, group); os.chmod(stage, 0o750)
            os.rename(stage, dest); fsync_dir(base)
    info=dest.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_gid!=group or stat.S_IMODE(info.st_mode)!=0o750:
        raise ValueError("Unsafe certificate directory")
    cert,key=dest/"cert.pem",dest/"key.pem"
    php.checked_file(cert); php.checked_file(key)
    info=key.lstat()
    if info.st_gid!=group or stat.S_IMODE(info.st_mode)!=0o640:
        raise ValueError("Unsafe TLS key")
    run("openssl", "verify", "-CAfile", str(cert), "-purpose", "sslserver", "-verify_hostname", domain, str(cert))
    if run("openssl", "x509", "-in", str(cert), "-pubkey", "-noout")!=run("openssl", "pkey", "-in", str(key), "-pubout"):
        raise ValueError("Certificate and key differ")


def overlaps(a,b):
    return a==b or a.startswith(b+"/") or b.startswith(a+"/")


def check_conflicts(value):
    domain=value["domain"]; account=f'bcacct-{value["user_id"]}'; relative=value["relative_root"]
    if os.path.lexists(php.DOCS/domain) or os.path.lexists(php.PANEL_DIR/"preview-php-enabled"/domain):
        raise ValueError("Legacy site collision")
    if REGISTRY.is_dir():
        for path in REGISTRY.iterdir():
            if path.name.startswith(".") or path.name==domain: continue
            record=load_record(path.name)
            for other in (record["current"],record["next"]):
                if other and other["user_id"]==value["user_id"] and overlaps(relative,other["relative_root"]):
                    raise ValueError("Managed document root overlap")
    for path in php.NGINX_HTTP_DIR.glob("*.conf"):
        if path.stem==domain or load_record(path.stem):continue
        legacy=php.dynamic_vhost(path.stem)
        if legacy and legacy[0]==account and overlaps(relative,legacy[1]):
            raise ValueError("Legacy PHP document root overlap")
    markers=php.DOCS/".active-roots"
    if os.path.lexists(markers):
        php.checked_dir(markers)
        for path in markers.iterdir():
            if path.name.startswith("."):continue
            parts=php.checked_file(path,300).decode("ascii").strip().split(" ")
            if len(parts)!=2 or not php.valid_rel_root(parts[1]):raise ValueError("Unsafe legacy root marker")
            if path.name==domain or (parts[0]==account and overlaps(relative,parts[1])):raise ValueError("Legacy migrated root overlap")


def ensure_runtime(value):
    aid=value["user_id"]; account=f"bcacct-{aid}";home=pathlib.Path("/home")/account
    pw=pwd.getpwnam(account)
    php.ensure_tenant_directory(home,value["relative_root"],pw.pw_uid,pw.pw_gid)
    php.ensure_bind_mount(account,home)
    php.ensure_nginx_group_dropin(account)
    if value["mode"]=="php":
        php.run([sys.executable,"-I",str(php.ROOT/"installer/apply-account-limits.py"),str(aid),"--native-resume"])
        php.write_fpm_config(account,home)
        svc=f"bluecloude-php-account@{account}.service"
        drop=php.SYSTEMD_DIR/f"{svc}.d";drop.mkdir(mode=0o755,exist_ok=True)
        put(drop/"10-account-slice.conf",f"[Service]\nSlice=bluecloude-acct-{aid}.slice\n".encode())
        php.run(["systemctl","daemon-reload"])
        php.run(["systemctl","enable","--now",svc])
        # Do not restart a working shared runtime on every domain creation.
        for _ in range(20):
            sock=pathlib.Path(f"/run/bluecloude-php-{account}/fpm.sock")
            if sock.exists() and stat.S_ISSOCK(sock.lstat().st_mode):break
            time.sleep(.25)
        else:raise ValueError("PHP runtime socket is not ready")


def retire_unused_php(account_id, domain):
    """Stop only this account's runtime, after the replacement route is live.

    Caller holds the hosting lock. Both journal sides are dependencies for
    other pending operations, because recovery may restore either route.
    Also preserve legacy consumers, including a TLS-only partial config.
    """
    if type(account_id) is not int or not 1 <= account_id <= 999999999 or not valid_domain(domain):
        raise ValueError("Invalid PHP retirement scope")
    if os.path.lexists(REGISTRY):
        php.checked_dir(REGISTRY)
        for path in REGISTRY.iterdir():
            if path.name.startswith(".") or path.name == domain:
                continue
            record = load_record(path.name)
            for route in (record["current"], record["next"]):
                if (route and route["user_id"] == account_id and route["mode"] == "php"
                        and not route["suspended"]):
                    return
    account = f"bcacct-{account_id}"
    socket_prefix = f"/run/bluecloude-php-{account}/".encode("ascii")
    for directory in (php.NGINX_HTTP_DIR, php.NGINX_TLS_DIR):
        php.checked_dir(directory)
        for path in directory.glob("*.conf"):
            if socket_prefix in php.checked_file(path):
                return
    service = f"bluecloude-php-account@{account}.service"
    # Disable as well as stop: a suspended account must not regain a dormant
    # runtime merely because the VM rebooted. Keep its configuration and data.
    run("systemctl", "disable", "--now", service)
    if (run("systemctl", "show", "--property=ActiveState", "--value", service).strip() != b"inactive"
            or run("systemctl", "show", "--property=UnitFileState", "--value", service).strip() != b"disabled"):
        raise ValueError("Unused PHP runtime did not become inactive and disabled")


def verify_route(domain, value):
    # Route-specific header proves that the new configuration, not the old
    # generation still serving during a reload, answered both probes.
    def request(args):
        response=run("curl","--noproxy","*","-sS","--max-time","2","-o","/dev/null","-D","-","-w","%{http_code}",*args).decode("ascii")
        headers,code=response[:-3],response[-3:]
        if value is not None:
            if code!="204" or f"x-bluecloude-route: {route_id(value)}" not in headers.lower().splitlines():
                raise ValueError("Wrong active route generation")
        elif code!="404":raise ValueError("HTTP route still present")
    for _ in range(12):
        try:
            request(["-H",f"Host: {domain}",f"http://127.0.0.1:8080{PROBE}"])
            if value is not None:
                request(["--cacert",str(php.TLS_CERT_DIR/domain/"cert.pem"),"--resolve",f"{domain}:8444:127.0.0.1",f"https://{domain}:8444{PROBE}"])
            else:
                result=subprocess.run(["curl","--noproxy","*","-sS","--max-time","2","-o","/dev/null","--resolve",f"{domain}:8444:127.0.0.1",f"https://{domain}:8444{PROBE}"],capture_output=True,timeout=4)
                if result.returncode!=35:raise ValueError("TLS route still present or unavailable")
            return
        except (ValueError,subprocess.SubprocessError):time.sleep(.25)
    raise ValueError("Route verification failed")


def reload_nginx():
    # The unprivileged Nginx unit validates before reload.
    php.run(["systemctl","reload","bluecloude-preview-nginx.service"])


def apply(domain,generation,expected_aid):
    if (not valid_domain(domain) or type(generation) is not int or not 1<=generation<=2147483647
            or type(expected_aid) is not int or not 1<=expected_aid<=999999999):
        raise ValueError("Invalid domain generation or account")
    # Provisioner takes its own lock. Validate the desired generation again
    # under the lifecycle lock before creating or altering any route.
    value,aid=desired_from_db(domain,generation)
    if aid!=expected_aid:raise ValueError("Pending domain account differs")
    if value and not value["suspended"]:
        php.run([sys.executable,"-I",str(php.ROOT/"installer/provision-hosting-home.py"),str(aid),"--native-resume"])
    with php.hosting_lock():
        value,aid=desired_from_db(domain,generation)
        if aid!=expected_aid:raise ValueError("Pending domain account differs")
        panel=php.checked_file(php.PANEL_DIR/"panel-domain",256).decode("ascii").strip()
        if not valid_domain(panel) or domain==panel or domain.endswith("."+panel):raise ValueError("Reserved management domain")
        record=load_record(domain)
        before=pair(domain)
        if record and record["pending"]:
            if record["generation"]!=generation or record["next"]!=value:raise ValueError("Pending generation differs")
            old=record["current"]
        elif record:
            old=record["current"]
            if record["generation"]==generation and old==value:
                if before!=render(old):raise ValueError("Committed route changed")
                verify_route(domain,value);return
            if record["generation"]+1!=generation or before!=render(old):raise ValueError("Active route or generation changed")
        else:
            old=None
            if before!=(None,None):raise ValueError("Unmanaged domain already exists")
            if value is None:
                verify_route(domain,None);return
            if generation!=1:raise ValueError("Missing prior managed route")
            if len(list(php.NGINX_HTTP_DIR.glob("*.conf")))>=100:raise ValueError("Global domain limit reached")
        if old and old["user_id"]!=aid:raise ValueError("Managed owner mismatch")
        old_pair,new_pair=render(old),render(value)
        if any(actual not in (prior,next_) for actual,prior,next_ in zip(before,old_pair,new_pair)):
            raise ValueError("Unknown partial route; refusing overwrite")
        if value:
            check_conflicts(value)
            ensure_certificate(domain)
            if not value["suspended"]:ensure_runtime(value)
        # The journal is durable before modifying either include.
        store_record(domain,dict(generation=generation,current=old,next=value,pending=True))
        # A previous attempt may already have activated the replacement and
        # reached runtime retirement. Do not reopen an old PHP route merely
        # because a retry cannot reload/verify the already staged pair.
        retiring = old and old["mode"] == "php" and (value is None or value["suspended"] or value["mode"] != "php")
        staged_retirement = retiring and record and record["pending"] and before == new_pair
        try:
            if staged_retirement:
                try:
                    verify_route(domain,value)
                except ValueError:
                    reload_nginx();verify_route(domain,value)
            else:
                for path,data in zip(php.vhost_paths(domain),new_pair):
                    remove(path) if data is None else put(path,data)
                reload_nginx();verify_route(domain,value)
        except BaseException:
            # Restore the previous committed pair, not a half-written pair,
            # unless a retiring route was already staged by an earlier attempt.
            if not staged_retirement:
                for path,data in zip(php.vhost_paths(domain),old_pair):
                    remove(path) if data is None else put(path,data)
                reload_nginx()
            raise
        # Do not roll back a verified blocked/static route if runtime cleanup
        # fails. Keep the root journal pending, so retry repeats cleanup before
        # committing the generation. Other routes still using PHP are preserved.
        if retiring:
            retire_unused_php(aid, domain)
        if value is None:remove(REGISTRY/domain)
        else:store_record(domain,dict(generation=generation,current=value,next=None,pending=False))


def verify_all():
    info=php.DATABASE.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600:
        raise ValueError("Unsafe database")
    expected={}
    with contextlib.closing(sqlite3.connect(php.DATABASE.as_uri()+"?mode=ro",uri=True)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hosting_managed_domains'").fetchone():
            for domain,aid,root,mode,suspended,op,gen,state in db.execute("SELECT domain,user_id,relative_root,mode,suspended,operation,generation,state FROM hosting_managed_domains"):
                if state!="active" or op!="apply":raise ValueError(f"Reconcile pending domain before update: {domain}")
                expected[domain]=(gen,validate(dict(domain=domain,user_id=aid,relative_root=root,mode=mode,suspended=bool(suspended)),domain))
    observed=set()
    if os.path.lexists(REGISTRY):
        php.checked_dir(REGISTRY)
        for path in REGISTRY.iterdir():
            if path.name.startswith("."):continue
            domain=path.name;inspect(domain);record=load_record(domain)
            if expected.get(domain)!=(record["generation"],record["current"]):raise ValueError(f"Domain database/journal mismatch: {domain}")
            observed.add(domain)
    if observed!=set(expected):raise ValueError("Missing native domain journal")


def main():
    if os.geteuid()!=0:raise ValueError("Root required")
    if len(sys.argv)==3 and sys.argv[1]=="--inspect":print(inspect(sys.argv[2]));return
    if len(sys.argv)==3 and sys.argv[1]=="--verify-route":
        domain=sys.argv[2]
        if inspect(domain)!="managed":raise ValueError("Managed domain required")
        record=load_record(domain)
        verify_route(domain,record["current"])
        print("suspended" if record["current"]["suspended"] else record["current"]["mode"])
        return
    if sys.argv[1:]==["--verify-all"]:
        verify_all()
        return
    if len(sys.argv)!=4:raise ValueError("Usage: DOMAIN GENERATION ACCOUNT_ID")
    apply(sys.argv[1],int(sys.argv[2]),int(sys.argv[3]));print("Managed route verified")


if __name__=="__main__":
    try:main()
    except (ValueError,OSError,sqlite3.Error,subprocess.SubprocessError,KeyError) as exc:
        print(f"Managed domain operation failed: {exc}",file=sys.stderr);sys.exit(1)
