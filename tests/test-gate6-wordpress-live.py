#!/usr/bin/env python3
"""Live Ubuntu VM Gate 6 WordPress Acceptance Test:
Zero-SSH hosting workflow via BlueCloude Panel APIs:
1. Create hosting account, domain, and MariaDB database via Panel API.
2. Upload official WordPress ZIP via Native Account File Manager (streaming upload)
   and extract into /home/bcacct-<id>/public_html via File Manager API.
3. Enable isolated dynamic PHP-FPM via Panel API (POST /api/v1/account/php/enable).
4. Complete real WordPress setup-config.php + install.php over HTTPS.
5. Verify: WordPress Dashboard login, MariaDB tables, Media upload, Themes & Plugins
   pages, Pretty Permalinks (/%postname%/ -> /hello-world/), PHP cgroup resource
   limits (bluecloude-acct-<id>.slice), account UID isolation, service restart
   persistence (Nginx + PHP-FPM + MariaDB), and MariaDB backup/restore!
"""
import argparse
import runpy
import http.client
import http.cookiejar
import json
import os
import pathlib
import pwd
import re
import secrets
import ssl
import sqlite3
import subprocess
import time
import urllib.parse
import urllib.request

WP_ZIP_CACHE = pathlib.Path("/tmp/bluecloude-wp-latest.zip")
WP_URL = "https://wordpress.org/latest.zip"
# 1x1 valid PNG bytes for real WordPress Media Upload test
TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def api_req(port: int, ctx: ssl.SSLContext, method: str, path: str, cookie: str = "", csrf: str = "", body=None, content_type: str = "application/json"):
    conn = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=115)
    headers = {"Origin": f"https://127.0.0.1:{port}"}
    if cookie:
        headers["Cookie"] = cookie
    if csrf:
        headers["X-CSRF-Token"] = csrf
    payload = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            payload = bytes(body)
            headers["Content-Type"] = content_type
            headers["Content-Length"] = str(len(payload))
        else:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    sc = resp.getheader("Set-Cookie", "")
    conn.close()
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except Exception:
        parsed = raw
    return resp.status, parsed, sc


def login(port: int, ctx: ssl.SSLContext, user: str, password: str) -> tuple[str, str]:
    for attempt in range(6):
        st, _, sc = api_req(port, ctx, "POST", "/api/v1/auth/login", body={"login": user, "password": password})
        if st != 429 or attempt == 5:
            break
        print("QA login rate limited; respecting Retry-After (60 seconds).", flush=True)
        time.sleep(60)
    assert st == 200, f"Login failed for {user}: {st}"
    cookie = sc.split(";", 1)[0]
    st, sess, _ = api_req(port, ctx, "GET", "/api/v1/auth/session", cookie=cookie)
    assert st == 200
    return cookie, sess["csrf_token"]


def wp_curl(domain: str, path: str, method: str = "GET", form: dict | None = None, cookie_jar: str = "", files: dict | None = None) -> tuple[int, str]:
    cert = f"/etc/hosting-panel/preview-tls/{domain}/cert.pem"
    cmd = [
        "curl", "-sS", "-L", "--max-redirs", "5",
        "--cacert", cert,
        "--resolve", f"{domain}:8444:127.0.0.1",
        "-w", "\n%{http_code}",
    ]
    if cookie_jar:
        cmd += ["-b", cookie_jar, "-c", cookie_jar]
    if files:
        for k, v in (form or {}).items():
            cmd += ["-F", f"{k}={v}"]
        for k, fpath in files.items():
            cmd += ["-F", f"{k}=@{fpath}"]
    elif form is not None:
        cmd += ["-X", "POST", "--data", urllib.parse.urlencode(form)]
    elif method != "GET":
        cmd += ["-X", method]
    cmd.append(f"https://{domain}:8444{path}")
    res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=60)
    body, code = res.stdout.rsplit("\n", 1)
    return int(code), body


def ensure_wp_zip() -> bytes:
    if not WP_ZIP_CACHE.is_file() or WP_ZIP_CACHE.stat().st_size < 10 * 1024 * 1024:
        print(f"Downloading official WordPress archive from {WP_URL}...")
        subprocess.run(["curl", "-fsSL", "--retry", "4", "--retry-delay", "2", "--retry-all-errors", "-o", str(WP_ZIP_CACHE), WP_URL], check=True, timeout=180)
    return WP_ZIP_CACHE.read_bytes()


def verify_retained(domain: str) -> int:
    """Read-only acceptance of a previously retained disposable QA installation.

    Never creates, deletes, reassigns or repairs a hosting resource. No secrets
    are read from wp-config.php or written to the console.
    """
    match = re.fullmatch(r"qa-wp-([a-f0-9]{8})\.test", domain)
    if match is None:
        raise SystemExit("Only the generated qa-wp-<8 hex digits>.test fixture is supported.")
    tag = match.group(1)
    db_path = pathlib.Path("/var/lib/hosting-panel/panel.sqlite3")
    with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
        rows = db.execute("""SELECT o.user_id, u.login_name, u.enabled
            FROM hosting_site_owners o JOIN users u ON u.id=o.user_id
            JOIN hosting_accounts a ON a.user_id=o.user_id
            WHERE o.domain=?""", (domain,)).fetchall()
        assert len(rows) == 1, "Missing or ambiguous retained owner"
        uid, login_name, enabled = rows[0]
        assert login_name == f"qa-wp-{tag}" and enabled == 1, "Fixture ownership or state changed"
        db_name = f"bc_{uid}_wp"
        assert db.execute("SELECT 1 FROM hosting_databases WHERE db_name=? AND user_id=? AND state='active'", (db_name, uid)).fetchone(), "Retained database metadata missing"
    acct = f"bcacct-{uid}"
    pw = pwd.getpwnam(acct)
    root = pathlib.Path(f"/home/{acct}/public_html")
    for name in ("wp-config.php", "index.php"):
        item = root / name
        assert not item.is_symlink() and item.is_file() and item.stat().st_uid == pw.pw_uid, f"Missing or incorrectly owned {name}"
    media = list((root / "wp-content/uploads").rglob(f"wp-media-{tag}.png"))
    assert len(media) == 1 and not media[0].is_symlink() and media[0].stat().st_uid == pw.pw_uid, "Retained media missing or incorrectly owned"
    svc = f"bluecloude-php-account@{acct}.service"
    for service in ("mariadb.service", "bluecloude-preview-nginx.service", svc):
        subprocess.run(["systemctl", "is-active", "--quiet", service], check=True, timeout=10)
    subprocess.run(["systemctl", "is-enabled", "--quiet", svc], check=True, timeout=10)
    cg = subprocess.run(["systemctl", "show", "-p", "ControlGroup", "--value", svc], capture_output=True, text=True, check=True, timeout=10).stdout.strip()
    assert f"bluecloude-acct-{uid}.slice/" in cg, "Retained PHP-FPM moved out of account slice"
    title = subprocess.run(["mariadb", "--no-defaults", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock", "--user=root", "--batch", "--skip-column-names", db_name, "-e", "SELECT option_value FROM wp_options WHERE option_name='blogname'"], capture_output=True, text=True, check=True, timeout=15).stdout.strip()
    assert title == "BlueCloude Live WordPress", "Retained database title changed"
    cert = f"/etc/hosting-panel/preview-tls/{domain}/cert.pem"
    for scheme, port in (("http", 8080), ("https", 8444)):
        url = f"{scheme}://{domain}:{port}/hello-world/"
        for _ in range(6):
            target = urllib.parse.urlsplit(url)
            assert (target.hostname == domain and target.scheme in ("http", "https")
                    and target.port == (8444 if target.scheme == "https" else 8080)
                    and not target.username and not target.password), "Unexpected redirect outside the fixture"
            result = subprocess.run(["curl", "--noproxy", "*", "-sS", "--cacert", cert,
                                     "--resolve", f"{domain}:8080:127.0.0.1", "--resolve", f"{domain}:8444:127.0.0.1", "-w", "\n%{http_code}\n%{redirect_url}",
                                     url], capture_output=True, text=True, check=True, timeout=60)
            body, status, redirect = result.stdout.rsplit("\n", 2)
            if status in ("301", "302", "303", "307", "308") and redirect:
                url = redirect
                continue
            assert status == "200" and "Hello world!" in body, f"Retained {scheme} WordPress route failed"
            break
        else:
            raise AssertionError(f"Too many redirects for retained {scheme} WordPress route")
    print(f"PASS: retained WordPress {domain}: owner, files, media, database, service, cgroup, HTTP and verified HTTPS.")
    return 0


def main() -> int:
    if os.geteuid() != 0:
        raise SystemExit("Run as root.")
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--retain-on-success", action="store_true", help="Keep the generated disposable QA site and its account/database only after all checks pass. Use only on a test VM.")
    mode.add_argument("--verify-retained", metavar="DOMAIN", help="Read-only verification of the retained QA site after update or reboot.")
    args = parser.parse_args()
    if args.verify_retained:
        return verify_retained(args.verify_retained)
    port = 8443
    env_file = pathlib.Path("/etc/hosting-panel/api.env")
    if env_file.is_file():
        for line in env_file.read_text().splitlines():
            if line.startswith("PANEL_LISTEN="):
                port = int(line.rsplit(":", 1)[1].strip())
    ctx = ssl.create_default_context(cafile="/etc/hosting-panel/tls/cert.pem")
    ctx.check_hostname = False

    admin_user, admin_pass = runpy.run_path(str(pathlib.Path(__file__).with_name('qa_credentials.py')))['credentials']()
    admin_cookie, admin_csrf = login(port, ctx, admin_user, admin_pass)

    wp_zip = ensure_wp_zip()
    print(f"WordPress ZIP ready ({len(wp_zip) // 1024} KiB).")

    tag = secrets.token_hex(4)
    wp_login = f"qa-wp-{tag}"
    wp_pass = secrets.token_hex(16)
    domain = f"qa-wp-{tag}.test"
    cookie_jar = f"/tmp/wp-jar-{tag}.txt"
    png_tmp = f"/tmp/wp-media-{tag}.png"
    dump_tmp = f"/tmp/wp-dump-{tag}.sql"
    pathlib.Path(png_tmp).write_bytes(TINY_PNG)

    st, u, _ = api_req(port, ctx, "POST", "/api/v1/admin/users/create", admin_cookie, admin_csrf, {"login": wp_login, "password": wp_pass, "role": "user"})
    assert st == 201, u
    uid = u["id"]
    acct = f"bcacct-{uid}"
    svc = f"bluecloude-php-account@{acct}.service"
    db_name = ""
    passed = False

    try:
        # 1. Create hosting account with real resource limits + domain + MariaDB database (ZERO SSH)
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/account", admin_cookie, admin_csrf, {
            "login": wp_login,
            "max_sites": 1,
            "max_databases": 1,
            "cpu_quota_percent": 150,
            "memory_max_mb": 384,
            "tasks_max": 64,
            "disk_quota_mb": 256,
            "inode_quota": 15000,
        })
        assert st == 200, r
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/admin/preview-sites/create", admin_cookie, admin_csrf, {"domain": domain})
        assert st == 201, r
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/assign", admin_cookie, admin_csrf, {"domain": domain, "user_id": uid})
        assert st == 200, r

        user_cookie, user_csrf = login(port, ctx, wp_login, wp_pass)

        # User creates MariaDB database via Panel API
        st, db, _ = api_req(port, ctx, "POST", "/api/v1/account/databases/create", user_cookie, user_csrf, {"suffix": "wp"})
        assert st == 201, db
        assert db["host"] == "localhost", "Unexpected application database endpoint"
        db_name = db["db_name"]
        db_user = db["db_user"]
        db_pass = db["password"]

        # 2. User uploads WordPress ZIP via Native Account File Manager & extracts into public_html!
        print("Uploading WordPress ZIP via File Manager streaming upload...")
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/upload?path=public_html/wordpress.zip", user_cookie, user_csrf, body=wp_zip, content_type="application/octet-stream")
        assert st == 200, r
        print("Extracting WordPress ZIP via File Manager...")
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "extract", "path": "public_html/wordpress.zip", "destination": "public_html", "strip_top_dir": True})
        assert st == 200, r
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "delete", "paths": ["public_html/wordpress.zip"]})
        assert st == 200, r

        # 3. User enables isolated dynamic PHP-FPM via Panel API (ZERO SSH)
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/php/enable", user_cookie, user_csrf, {"domain": domain, "relative_root": "public_html"})
        assert st == 200, r

        # Wait briefly for FPM readiness
        for _ in range(30):
            code, body = wp_curl(domain, "/wp-admin/setup-config.php?step=1")
            if code == 200:
                break
            time.sleep(0.2)
        assert code == 200 and "dbname" in body, f"setup-config failed: {code}"

        # 4. Complete WordPress setup-config.php (writes wp-config.php as bcacct-<id>!)
        print("Running WordPress setup-config.php...")
        code, body = wp_curl(domain, "/wp-admin/setup-config.php?step=2", form={
            "dbname": db_name,
            "uname": db_user,
            "pwd": db_pass,
            "dbhost": db["host"],
            "prefix": "wp_",
            "submit": "Submit",
        })
        assert code == 200 and "install.php" in body, f"setup-config step 2 failed: {code}"
        wp_cfg = pathlib.Path(f"/home/{acct}/public_html/wp-config.php")
        assert wp_cfg.is_file(), "wp-config.php was not created"
        pw = pwd.getpwnam(acct)
        assert wp_cfg.stat().st_uid == pw.pw_uid, "wp-config.php not owned by account UID"

        # Complete WordPress install.php
        print("Running WordPress install.php...")
        wp_admin_pass = "WpPass!" + secrets.token_hex(6)
        code, body = wp_curl(domain, "/wp-admin/install.php?step=2", form={
            "weblog_title": "BlueCloude Live WordPress",
            "user_name": "wpadmin",
            "admin_password": wp_admin_pass,
            "admin_password2": wp_admin_pass,
            "admin_email": "admin@bluecloude.test",
            "blog_public": "0",
            "Submit": "Install WordPress",
            "language": "",
        })
        assert code == 200 and ("Success!" in body or "wp-login.php" in body), f"WP install failed: {code}"

        # 5. Verify WordPress Front Page & Dashboard Login
        code, front = wp_curl(domain, "/")
        assert code == 200 and "BlueCloude Live WordPress" in front, f"Front page failed: {code}"

        print("Logging into WordPress Dashboard...")
        wp_curl(domain, "/wp-login.php", cookie_jar=cookie_jar)
        code, dash = wp_curl(domain, "/wp-login.php", form={
            "log": "wpadmin",
            "pwd": wp_admin_pass,
            "wp-submit": "Log In",
            "redirect_to": f"https://{domain}:8444/wp-admin/",
            "testcookie": "1",
        }, cookie_jar=cookie_jar)
        assert code == 200 and "Dashboard" in dash, f"Dashboard login failed: {code}"

        # 6. Verify Themes & Plugins screens
        code_th, body_th = wp_curl(domain, "/wp-admin/themes.php", cookie_jar=cookie_jar)
        assert code_th == 200 and "Themes" in body_th, f"Themes screen failed: {code_th}"
        code_pl, body_pl = wp_curl(domain, "/wp-admin/plugins.php", cookie_jar=cookie_jar)
        assert code_pl == 200 and "Plugins" in body_pl, f"Plugins screen failed: {code_pl}"

        # 7. Verify Real WordPress Media Upload!
        print("Testing real WordPress Media Upload...")
        code_mn, body_mn = wp_curl(domain, "/wp-admin/media-new.php", cookie_jar=cookie_jar)
        m_nonce = re.search(r'name="_wpnonce"\s+value="([^"]+)"', body_mn)
        assert m_nonce, "Could not find _wpnonce on media-new.php"
        code_up, body_up = wp_curl(domain, "/wp-admin/async-upload.php", form={
            "_wpnonce": m_nonce.group(1),
            "action": "upload-attachment",
            "name": f"qa-{tag}.png",
        }, files={"async-upload": png_tmp}, cookie_jar=cookie_jar)
        assert code_up == 200 and f"wp-media-{tag}.png" in body_up, f"Media upload failed: {code_up} {body_up[:200]}"
        uploads = list(pathlib.Path(f"/home/{acct}/public_html/wp-content/uploads").rglob(f"wp-media-{tag}.png"))
        assert uploads, "Uploaded PNG not found in wp-content/uploads"
        assert uploads[0].stat().st_uid == pw.pw_uid, "Uploaded media not owned by account UID"

        # 8. Enable Pretty Permalinks (/%postname%/) and verify /hello-world/
        print("Testing WordPress Pretty Permalinks (/%postname%/)...")
        code_pm, body_pm = wp_curl(domain, "/wp-admin/options-permalink.php", cookie_jar=cookie_jar)
        p_nonce = re.search(r'name="_wpnonce"\s+value="([^"]+)"', body_pm)
        assert p_nonce, "Could not find permalink _wpnonce"
        code_ps, _ = wp_curl(domain, "/wp-admin/options-permalink.php", form={
            "_wpnonce": p_nonce.group(1),
            "_wp_http_referer": "/wp-admin/options-permalink.php",
            "selection": "/%postname%/",
            "permalink_structure": "/%postname%/",
            "submit": "Save Changes",
        }, cookie_jar=cookie_jar)
        assert code_ps == 200
        code_hw, body_hw = wp_curl(domain, "/hello-world/")
        assert code_hw == 200 and "Hello world!" in body_hw, f"Pretty permalink /hello-world/ failed: {code_hw}"

        # 9. Verify PHP Resource Limits (account systemd slice)
        cg = subprocess.run(["systemctl", "show", "-p", "ControlGroup", "--value", svc], capture_output=True, text=True, check=True).stdout.strip()
        assert f"bluecloude-acct-{uid}.slice" in cg, f"WP PHP-FPM not in account slice: {cg!r}"

        # 10. Verify Service Restart Persistence (PHP-FPM + Nginx + MariaDB)
        print("Testing service restart persistence (MariaDB, Nginx, PHP-FPM)...")
        subprocess.run(["systemctl", "restart", "mariadb.service", "bluecloude-preview-nginx.service", svc], check=True)
        for _ in range(30):
            code_r, body_r = wp_curl(domain, "/hello-world/")
            if code_r == 200 and "Hello world!" in body_r:
                break
            time.sleep(0.2)
        assert code_r == 200 and "Hello world!" in body_r, f"Post-restart WP failed: {code_r}"

        # 11. Verify MariaDB Backup & Restore of live WordPress database!
        print("Testing WordPress MariaDB backup and restore...")
        with open(dump_tmp, "wb") as df:
            subprocess.run(["mariadb-dump", "--no-defaults", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock", "--user=root", "--single-transaction", db_name], stdout=df, check=True)
        assert pathlib.Path(dump_tmp).stat().st_size > 10000
        # Corrupt site title in DB, verify change, then restore dump and verify original title returns!
        subprocess.run(["mariadb", "--no-defaults", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock", "--user=root", db_name, "-e", "UPDATE wp_options SET option_value='CORRUPTED_TITLE' WHERE option_name='blogname';"], check=True)
        _, body_c = wp_curl(domain, "/")
        assert "CORRUPTED_TITLE" in body_c
        with open(dump_tmp, "rb") as df:
            subprocess.run(["mariadb", "--no-defaults", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock", "--user=root", db_name], stdin=df, check=True)
        _, body_restored = wp_curl(domain, "/")
        assert "BlueCloude Live WordPress" in body_restored, "Backup restore did not recover WordPress site title!"

        if args.retain_on_success:
            verify_retained(domain)
        print(f"PASS: Gate 6 WordPress Acceptance PASSED end-to-end ({domain}): zero-SSH install, Dashboard, MariaDB, Media upload, Themes/Plugins, Permalinks, cgroup slice, service restart persistence, and Backup/Restore!")
        passed = True
    finally:
        for f in (cookie_jar, png_tmp, dump_tmp):
            if os.path.exists(f):
                os.unlink(f)
        if args.retain_on_success and passed:
            print(f"RETAINED QA DOMAIN: {domain}")
            print(f"Verify after update/reboot: sudo python3 -I -B tests/test-gate6-wordpress-live.py --verify-retained {domain}")
            print("The disposable account, database, files and runtime are intentionally retained. Temporary test credential and cookie files were not retained.")
        else:
            subprocess.run(["systemctl", "stop", svc], check=False)
            subprocess.run(["systemctl", "disable", svc], check=False)
            if db_name:
                api_req(port, ctx, "POST", "/api/v1/admin/hosting/databases/delete", admin_cookie, admin_csrf, {"db_name": db_name})
            # Tear down only this disposable site's routing before releasing ownership.
            for folder in ("preview-sites", "preview-tls-conf"):
                pathlib.Path(f"/etc/hosting-panel/{folder}/{domain}.conf").unlink(missing_ok=True)
            subprocess.run(["systemctl", "reload", "bluecloude-preview-nginx.service"], check=True)
            api_req(port, ctx, "POST", "/api/v1/admin/hosting/assign", admin_cookie, admin_csrf, {"domain": domain, "user_id": 0})
            api_req(port, ctx, "POST", "/api/v1/admin/hosting/account", admin_cookie, admin_csrf, {"login": wp_login, "max_sites": 0})
            api_req(port, ctx, "POST", "/api/v1/admin/users/update", admin_cookie, admin_csrf, {"id": uid, "role": "user", "enabled": False})
            for p in (
                f"/etc/hosting-panel/preview-sites/{domain}.conf",
                f"/etc/hosting-panel/preview-tls-conf/{domain}.conf",
                f"/etc/systemd/system/bluecloude-preview-nginx.service.d/60-home-{acct}.conf",
                f"/etc/systemd/system/{svc}.d/10-account-slice.conf",
            ):
                if os.path.exists(p):
                    os.unlink(p)
            mnt = f"/var/lib/bluecloude-preview-sites/.account-homes/{acct}"
            subprocess.run(["umount", mnt], check=False, capture_output=True)
            subprocess.run(["rm", "-rf", "--", mnt, f"/etc/bluecloude-php-accounts/{acct}", f"/var/lib/bluecloude-preview-sites/{domain}", f"/etc/hosting-panel/preview-tls/{domain}"], check=False)
            subprocess.run(["userdel", acct], check=False, capture_output=True)
            subprocess.run(["groupdel", acct], check=False, capture_output=True)
            subprocess.run(["rm", "-rf", "--", f"/home/{acct}", f"/var/lib/hosting-panel-homes/{uid}.json"], check=False)
            subprocess.run(["systemctl", "daemon-reload"], check=False)
            subprocess.run(["systemctl", "restart", "bluecloude-preview-nginx.service"], check=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
