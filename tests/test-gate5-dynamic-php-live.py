#!/usr/bin/env python3
"""Live Ubuntu VM Gate 5 acceptance test:
Verifies isolated dynamic PHP-FPM execution from /home/bcacct-<id>/public_html,
MariaDB CRUD over loopback, WordPress PHP extensions, URL rewrites, cross-tenant
and panel isolation, dotfile blocking, account cgroup slice membership, and
non-download of .php source when FPM is stopped (HTTP 502).
"""
import runpy
import http.client
import importlib.util
import json
import os
import pathlib
import pwd
import secrets
import ssl
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
ENABLE_PHP = ROOT / "installer" / "enable-account-php.py"
_login_spec = importlib.util.spec_from_file_location("qa_login", ROOT / "tests/test-gate4-home-files-live.py")
_login = importlib.util.module_from_spec(_login_spec)
_login_spec.loader.exec_module(_login)


def api_req(port: int, ctx: ssl.SSLContext, method: str, path: str, cookie: str = "", csrf: str = "", body: dict | None = None):
    conn = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=115)
    headers = {"Origin": f"https://127.0.0.1:{port}"}
    if cookie:
        headers["Cookie"] = cookie
    if csrf:
        headers["X-CSRF-Token"] = csrf
    payload = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body).encode("utf-8")
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    raw = resp.read().decode("utf-8", errors="replace")
    set_cookie = resp.getheader("Set-Cookie") or ""
    conn.close()
    return resp.status, (json.loads(raw) if raw.startswith("{") else raw), set_cookie


def curl_https(domain: str, path: str) -> tuple[int, str]:
    cert = f"/etc/hosting-panel/preview-tls/{domain}/cert.pem"
    res = subprocess.run(
        [
            "curl",
            "--noproxy",
            "*",
            "-sS",
            "--max-time",
            "10",
            "--cacert",
            cert,
            "--resolve",
            f"{domain}:8444:127.0.0.1",
            "-w",
            "\n%{http_code}",
            f"https://{domain}:8444{path}",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    body, code = res.stdout.rsplit("\n", 1)
    return int(code), body


def main() -> int:
    if os.geteuid() != 0:
        print("Run as root on the Ubuntu VM.", file=sys.stderr)
        return 1

    port = int(pathlib.Path("/etc/hosting-panel/port").read_text(encoding="utf-8").strip())
    ctx = ssl.create_default_context(cafile="/etc/hosting-panel/tls/cert.pem")
    admin_user, admin_pw = runpy.run_path(str(pathlib.Path(__file__).with_name('qa_credentials.py')))['credentials']()

    cookie, csrf = _login.login(port, ctx, admin_user, admin_pw)

    tag = secrets.token_hex(4)
    domain = f"qa-dyn-{tag}.test"
    login_a = f"qa-phpa-{tag}"
    login_b = f"qa-phpb-{tag}"
    pw_str = f"Gate5TestPass-{secrets.token_hex(8)}"

    # Create two users + enable hosting accounts (Gate 3 auto-provisions Linux homes & slices)
    st, ua, _ = api_req(port, ctx, "POST", "/api/v1/admin/users/create", cookie, csrf, {"login": login_a, "role": "user", "password": pw_str})
    assert st == 201, f"Create user A failed: {st} {ua}"
    uid_a = ua["id"]
    st, ub, _ = api_req(port, ctx, "POST", "/api/v1/admin/users/create", cookie, csrf, {"login": login_b, "role": "user", "password": pw_str})
    assert st == 201, f"Create user B failed: {st} {ub}"
    uid_b = ub["id"]

    st, _, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/account", cookie, csrf, {"login": login_a, "max_sites": 2, "max_databases": 2})
    assert st == 200
    st, _, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/account", cookie, csrf, {"login": login_b, "max_sites": 1, "max_databases": 0})
    assert st == 200

    # Create website & MariaDB database for A via API
    st, _, _ = api_req(port, ctx, "POST", "/api/v1/admin/preview-sites/create", cookie, csrf, {"domain": domain})
    assert st == 201, f"Site create failed: {st}"
    st, _, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/assign", cookie, csrf, {"domain": domain, "user_id": uid_a})
    assert st == 200
    st, db_creds, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/databases/create", cookie, csrf, {"user_id": uid_a, "suffix": "wp"})
    assert st == 201, f"DB create failed: {st}"
    assert db_creds["host"] == "localhost", "Unexpected application database endpoint"

    acct_a = f"bcacct-{uid_a}"
    acct_b = f"bcacct-{uid_b}"
    svc_a = f"bluecloude-php-account@{acct_a}.service"
    docroot = pathlib.Path("/home") / acct_a / "public_html"

    try:
        # Reject a tenant-controlled link before any privileged metadata change.
        pw_a = pwd.getpwnam(acct_a)
        pw_b = pwd.getpwnam(acct_b)
        docroot.mkdir(mode=0o750, exist_ok=True)
        os.chown(docroot, pw_a.pw_uid, pw_a.pw_gid)
        peer = pathlib.Path('/home') / acct_b / 'public_html'
        peer.mkdir(mode=0o750, exist_ok=True)
        os.chown(peer, pw_b.pw_uid, pw_b.pw_gid)
        before = peer.stat()
        link = docroot / 'escape'
        link.symlink_to(peer, target_is_directory=True)
        try:
            bad = subprocess.run([sys.executable, '-I', str(ENABLE_PHP), str(uid_a), domain, 'public_html/escape'], capture_output=True, text=True)
            assert bad.returncode != 0, 'Unsafe document root accepted'
            after = peer.stat()
            assert (after.st_uid, after.st_gid, after.st_mode) == (before.st_uid, before.st_gid, before.st_mode)
        finally:
            link.unlink()
        # Enable dynamic PHP-FPM for A's domain
        res = subprocess.run([sys.executable, "-I", str(ENABLE_PHP), str(uid_a), domain, "public_html"], capture_output=True, text=True, timeout=60)
        if res.returncode != 0:
            # This helper has only fixture IDs/paths as arguments, not credentials.
            print("Legacy PHP conversion diagnostics (private QA report):", flush=True)
            print(res.stderr[-4000:], file=sys.stderr, flush=True)
            raise AssertionError(f"PHP conversion failed: exit {res.returncode}")
        info = json.loads(res.stdout)
        assert info["status"] == "active"
        st, _, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/assign", cookie, csrf, {"domain": domain, "user_id": uid_b})
        assert st == 409, f"Active PHP ownership transfer must be denied: {st}"
        assert curl_https(domain, "/__bluecloude_runtime_check")[0] == 204

        pw_a = pwd.getpwnam(acct_a)
        app_php = f"""<?php
header('Content-Type: application/json');
$stage = 'extensions';
try {{
if (!class_exists('mysqli') || !function_exists('posix_getuid')) {{ throw new RuntimeException('missing runtime extension'); }}
$stage = 'connect';
$mysqli = new mysqli('{db_creds['host']}', '{db_creds['db_user']}', '{db_creds['password']}', '{db_creds['db_name']}');
if ($mysqli->connect_errno) {{ throw new RuntimeException('database connection', $mysqli->connect_errno); }}
$stage = 'query';
$mysqli->query("CREATE TABLE IF NOT EXISTS g5 (v VARCHAR(32))");
$mysqli->query("DELETE FROM g5");
$mysqli->query("INSERT INTO g5 VALUES ('php-mariadb-ok')");
$val = $mysqli->query("SELECT v FROM g5")->fetch_row()[0];
$exts = [];
foreach (['mysqli','pdo_mysql','mbstring','xml','gd','zip','curl','intl'] as $e) {{ $exts[$e] = extension_loaded($e); }}
echo json_encode([
    'db' => $val,
    'uid' => posix_getuid(),
    'panel_access' => is_readable('/etc/hosting-panel/port') || is_readable('/var/lib/hosting-panel/panel.sqlite3'),
    'peer_access' => is_readable('/home/{acct_b}'),
    'exts' => $exts,
]);
}} catch (Throwable $e) {{
    http_response_code(500);
    echo json_encode(['qa_stage' => $stage, 'qa_errno' => (int)$e->getCode()]);
}}
"""
        index_php = "<?php echo 'REWRITE:' . ($_SERVER['REQUEST_URI'] ?? '');"
        (docroot / "app.php").write_text(app_php, encoding="utf-8")
        (docroot / "index.php").write_text(index_php, encoding="utf-8")
        (docroot / ".env").write_text("SECRET_KEY=do_not_leak\n", encoding="utf-8")
        for f in ("app.php", "index.php", ".env"):
            os.chown(docroot / f, pw_a.pw_uid, pw_a.pw_gid)
            os.chmod(docroot / f, 0o640 if f != ".env" else 0o600)

        # 1. Verified HTTPS dynamic PHP + MariaDB CRUD + isolation + extensions
        code, body = curl_https(domain, "/app.php")
        if code != 200:
            try:
                diagnostic = json.loads(body)
            except (ValueError, TypeError):
                diagnostic = {}
            if isinstance(diagnostic, dict) and diagnostic.get('qa_stage') in ('extensions', 'connect', 'query') and type(diagnostic.get('qa_errno')) is int:
                print(f"Gate 5 PHP diagnostic: stage={diagnostic['qa_stage']} errno={diagnostic['qa_errno']}", flush=True)
            raise AssertionError(f"Expected 200 from /app.php, got {code} (response body withheld)")
        parsed = json.loads(body)
        assert parsed["db"] == "php-mariadb-ok", parsed
        assert parsed["uid"] == pw_a.pw_uid, parsed
        assert parsed["panel_access"] is False, parsed
        assert parsed["peer_access"] is False, parsed
        assert all(parsed["exts"].values()), parsed

        # 2. WordPress-style pretty permalink rewrite via try_files -> index.php
        code_rw, body_rw = curl_https(domain, "/pretty/permalink")
        assert code_rw == 200 and body_rw == "REWRITE:/pretty/permalink", f"Rewrite failed: {code_rw} {body_rw!r}"

        # 3. Hidden dotfile (.env) MUST NOT be served
        code_env, body_env = curl_https(domain, "/.env")
        assert code_env == 404 and "SECRET_KEY" not in body_env, f".env leaked: {code_env} {body_env!r}"

        for name in ('source.PHP', 'source.php.bak'):
            (docroot / name).write_text('<?php /* GATE5_SECRET */', encoding='utf-8')
            os.chown(docroot / name, pw_a.pw_uid, pw_a.pw_gid)
            os.chmod(docroot / name, 0o640)
            code, body = curl_https(domain, '/' + name)
            assert code == 404 and 'GATE5_SECRET' not in body, (name, code)
        # 4. Stop PHP-FPM -> Nginx MUST return 502 and NEVER leak PHP source code!
        subprocess.run(["systemctl", "stop", svc_a], check=True)
        code_down, body_down = curl_https(domain, "/app.php")
        assert code_down == 502 and "<?php" not in body_down and db_creds["password"] not in body_down, (
            f"SECURITY FAILURE when FPM stopped: HTTP {code_down}"
        )

        # 5. Restart FPM -> verify HTTP 200 and cgroup slice membership
        subprocess.run(["systemctl", "start", svc_a], check=True)
        code_up, body_up = 0, ""
        for _ in range(30):
            code_up, body_up = curl_https(domain, "/app.php")
            if code_up == 200:
                break
            time.sleep(0.1)
        assert code_up == 200, f"Expected 200 after FPM restart, got {code_up} (response body withheld)"
        cg = subprocess.run(["systemctl", "show", "-p", "ControlGroup", "--value", svc_a], capture_output=True, text=True, check=True).stdout.strip()
        assert f"bluecloude-acct-{uid_a}.slice" in cg, f"FPM not in account slice: {cg!r}"

        print(f"PASS: Gate 5 dynamic PHP-FPM, MariaDB CRUD, isolation, rewrites, .env block, 502-on-stop, and cgroup slice verified ({domain}).")
    finally:
        subprocess.run(["systemctl", "stop", svc_a], check=False)
        subprocess.run(["systemctl", "disable", svc_a], check=False)
        api_req(port, ctx, "POST", "/api/v1/admin/hosting/databases/delete", cookie, csrf, {"db_name": db_creds["db_name"]})
        # Tear down only this disposable site's routing before releasing ownership.
        for folder in ("preview-sites", "preview-tls-conf"):
            pathlib.Path(f"/etc/hosting-panel/{folder}/{domain}.conf").unlink(missing_ok=True)
        subprocess.run(["systemctl", "reload", "bluecloude-preview-nginx.service"], check=True)
        api_req(port, ctx, "POST", "/api/v1/admin/hosting/assign", cookie, csrf, {"domain": domain, "user_id": 0})
        api_req(port, ctx, "POST", "/api/v1/admin/hosting/account", cookie, csrf, {"login": login_a, "max_sites": 0})
        api_req(port, ctx, "POST", "/api/v1/admin/hosting/account", cookie, csrf, {"login": login_b, "max_sites": 0})
        api_req(port, ctx, "POST", "/api/v1/admin/users/update", cookie, csrf, {"id": uid_a, "role": "user", "enabled": False})
        api_req(port, ctx, "POST", "/api/v1/admin/users/update", cookie, csrf, {"id": uid_b, "role": "user", "enabled": False})
        # Remove disposable Nginx vhosts and account home mount
        for p in (
            f"/etc/hosting-panel/preview-sites/{domain}.conf",
            f"/etc/hosting-panel/preview-tls-conf/{domain}.conf",
            f"/etc/systemd/system/bluecloude-preview-nginx.service.d/60-home-{acct_a}.conf",
            f"/etc/systemd/system/{svc_a}.d/10-account-slice.conf",
        ):
            if os.path.exists(p):
                os.unlink(p)
        mnt = f"/var/lib/bluecloude-preview-sites/.account-homes/{acct_a}"
        subprocess.run(["umount", mnt], check=False, capture_output=True)
        subprocess.run(["rm", "-rf", "--", mnt, f"/etc/bluecloude-php-accounts/{acct_a}", f"/var/lib/bluecloude-preview-sites/{domain}", f"/etc/hosting-panel/preview-tls/{domain}"], check=False)
        for uid, acct in ((uid_a, acct_a), (uid_b, acct_b)):
            subprocess.run(["userdel", acct], check=False, capture_output=True)
            subprocess.run(["groupdel", acct], check=False, capture_output=True)
            subprocess.run(["rm", "-rf", "--", f"/home/{acct}", f"/var/lib/hosting-panel-homes/{uid}.json"], check=False)
        subprocess.run(["systemctl", "daemon-reload"], check=False)
        subprocess.run(["systemctl", "restart", "bluecloude-preview-nginx.service"], check=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
