#!/usr/bin/env python3
"""Live Ubuntu VM Gate 4 acceptance test:
Verifies Native Account File Manager directly on /home/bcacct-<id>:
- User-scoped access directly to /home/bcacct-<id>
- mkdir, create, read/edit, streaming upload/download, chmod, rename, copy, move,
  compress, extract, trash, restore, permanent delete
- Native Linux UID/GID ownership (bcacct-<id>:bcacct-<id>)
- Security: path traversal denial, symlink escape denial, cross-user 403, storage quota 409
- Zero-SSH PHP enablement via POST /api/v1/account/php/enable
"""
import runpy
import http.client
import io
import json
import os
import pathlib
import pwd
import secrets
import ssl
import subprocess
import time
import urllib.parse
import zipfile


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
    set_cookie = resp.getheader("Set-Cookie", "")
    conn.close()
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except Exception:
        parsed = raw
    return resp.status, parsed, set_cookie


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


def main() -> int:
    if os.geteuid() != 0:
        raise SystemExit("Run as root.")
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

    tag = secrets.token_hex(4)
    login_a = f"qa-fm-a-{tag}"
    login_b = f"qa-fm-b-{tag}"
    pass_a = secrets.token_hex(16)
    pass_b = secrets.token_hex(16)
    domain = f"qa-fm-{tag}.test"

    st, ua, _ = api_req(port, ctx, "POST", "/api/v1/admin/users/create", admin_cookie, admin_csrf, {"login": login_a, "password": pass_a, "role": "user"})
    assert st == 201, ua
    uid_a = ua["id"]
    st, ub, _ = api_req(port, ctx, "POST", "/api/v1/admin/users/create", admin_cookie, admin_csrf, {"login": login_b, "password": pass_b, "role": "user"})
    assert st == 201, ub
    uid_b = ub["id"]
    acct_a, acct_b = f"bcacct-{uid_a}", f"bcacct-{uid_b}"
    svc_a = f"bluecloude-php-account@{acct_a}.service"

    try:
        # Provision both accounts via API (A has 64 MiB / 500 inode quota to test quota enforcement)
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/account", admin_cookie, admin_csrf, {"login": login_a, "max_sites": 2, "disk_quota_mb": 64, "inode_quota": 500})
        assert st == 200, r
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/account", admin_cookie, admin_csrf, {"login": login_b, "max_sites": 1})
        assert st == 200, r
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/admin/preview-sites/create", admin_cookie, admin_csrf, {"domain": domain})
        assert st == 201, r
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/assign", admin_cookie, admin_csrf, {"domain": domain, "user_id": uid_a})
        assert st == 200, r

        user_cookie, user_csrf = login(port, ctx, login_a, pass_a)

        # 1. Direct listing of /home/bcacct-<id>
        st, res, _ = api_req(port, ctx, "GET", "/api/v1/account/home-files/list?path=", user_cookie)
        assert st == 200 and res["home"] == f"/home/{acct_a}", res
        names = [e["name"] for e in res["entries"]]
        assert "public_html" in names, names

        # 2. mkdir, create, read, write, chmod
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "mkdir", "path": "public_html/sub"})
        assert st == 200, r
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "create", "path": "public_html/hello.php", "content": "<?php echo 'hello';"})
        assert st == 200, r
        st, r, _ = api_req(port, ctx, "GET", "/api/v1/account/home-files/read?path=public_html/hello.php", user_cookie)
        assert st == 200 and "hello" in r["content"], r
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "write", "path": "public_html/hello.php", "content": "<?php echo 'GATE4_OK';"})
        assert st == 200, r
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "chmod", "path": "public_html/hello.php", "mode": "0640"})
        assert st == 200 and r["mode"] == "0640", r

        # Verify native Linux ownership
        pw_a = pwd.getpwnam(acct_a)
        hello_stat = os.stat(f"/home/{acct_a}/public_html/hello.php")
        assert hello_stat.st_uid == pw_a.pw_uid and hello_stat.st_gid == pw_a.pw_gid, hello_stat
        assert (hello_stat.st_mode & 0o777) == 0o640
        st, usage, _ = api_req(port, ctx, "GET", "/api/v1/account/home-files/usage", user_cookie)
        assert st == 200 and usage["account_id"] == uid_a and usage["logical_bytes"] >= hello_stat.st_size, usage
        assert usage["disk_quota_bytes"] == 64 * 1048576 and usage["inode_quota"] == 500 and isinstance(usage["kernel_quota_enforced"], bool), usage
        st, admin_usage, _ = api_req(port, ctx, "GET", f"/api/v1/admin/hosting/home-files/usage?account_id={uid_a}", admin_cookie)
        assert st == 200 and admin_usage == usage, admin_usage
        st, _, _ = api_req(port, ctx, "GET", f"/api/v1/admin/hosting/home-files/usage?account_id={uid_b}", user_cookie)
        assert st == 403
        st, _, _ = api_req(port, ctx, "GET", f"/api/v1/account/home-files/usage?account_id={uid_b}", user_cookie)
        assert st == 400
        print("PASS: tenant home usage, quota scope and administrator authorization.")

        # 3. Streaming upload (ZIP) + download + extract + compress
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("extracted/test.php", "<?php echo 'ZIP_OK';")
            zf.writestr("extracted/data.txt", "gate4-data")
        zip_bytes = buf.getvalue()
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/upload?path=" + urllib.parse.quote("public_html/pkg.zip"), user_cookie, user_csrf, body=zip_bytes, content_type="application/octet-stream")
        assert st == 200 and r["size"] == len(zip_bytes), r
        st, raw_dl, _ = api_req(port, ctx, "GET", "/api/v1/account/home-files/download?path=" + urllib.parse.quote("public_html/pkg.zip"), user_cookie)
        assert st == 200 and raw_dl == zip_bytes
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "extract", "path": "public_html/pkg.zip", "destination": "public_html"})
        assert st == 200, r
        assert pathlib.Path(f"/home/{acct_a}/public_html/extracted/test.php").is_file()

        # Copy, rename, move, compress
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "copy", "path": "public_html/extracted/data.txt", "destination": "public_html/sub/data-copy.txt"})
        assert st == 200, r
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "rename", "path": "public_html/sub/data-copy.txt", "destination": "public_html/sub/data-renamed.txt"})
        assert st == 200, r
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "compress", "paths": ["public_html/sub"], "destination": "public_html/sub.zip"})
        assert st == 200, r

        # 4. Trash, list_trash, restore_trash, permanent delete
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "trash", "paths": ["public_html/sub.zip"]})
        assert st == 200 and r["trash_count"] == 1, r
        assert not pathlib.Path(f"/home/{acct_a}/public_html/sub.zip").exists()
        st, tr, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "list_trash"})
        assert st == 200 and len(tr["items"]) == 1, tr
        tid = tr["items"][0]["id"]
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "restore_trash", "trash_id": tid})
        assert st == 200 and r["trash_count"] == 0, r
        assert pathlib.Path(f"/home/{acct_a}/public_html/sub.zip").is_file()
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "delete", "paths": ["public_html/sub.zip"]})
        assert st == 200, r

        # 5. Security: path traversal, symlink escape, cross-tenant 403, storage quota 409
        st, r, _ = api_req(port, ctx, "GET", "/api/v1/account/home-files/read?path=../etc/passwd", user_cookie)
        assert st == 400, r
        os.symlink("/etc/passwd", f"/home/{acct_a}/public_html/evil-link")
        st, r, _ = api_req(port, ctx, "GET", "/api/v1/account/home-files/read?path=public_html/evil-link", user_cookie)
        assert st == 400 and r.get("status") == "symlink_denied", r
        st, r, _ = api_req(port, ctx, "GET", f"/api/v1/admin/hosting/home-files/list?account_id={uid_b}", user_cookie)
        assert st == 403, r
        # Quota check: 500 inode limit, try extracting a 550-file ZIP -> 409 inode_quota_exceeded
        qbuf = io.BytesIO()
        with zipfile.ZipFile(qbuf, "w") as qz:
            for idx in range(550):
                qz.writestr(f"q/f{idx}.txt", "x")
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/upload?path=public_html/quota.zip", user_cookie, user_csrf, body=qbuf.getvalue(), content_type="application/octet-stream")
        assert st == 200, r
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/home-files/op", user_cookie, user_csrf, {"action": "extract", "path": "public_html/quota.zip", "destination": "public_html"})
        assert st == 409 and r.get("status") == "inode_quota_exceeded", r

        # 6. Zero-SSH Dynamic PHP enablement via API!
        php_started_at = int(time.time())
        st, r, _ = api_req(port, ctx, "POST", "/api/v1/account/php/enable", user_cookie, user_csrf, {"domain": domain, "relative_root": "public_html"})
        if st >= 500:
            print("Recent account worker diagnostics (private QA report):", flush=True)
            try:
                subprocess.run(["/usr/bin/journalctl", "-u", "bluecloude-account@*.service", "--since", f"@{php_started_at}", "-n", "60", "--no-pager"], check=False, timeout=15)
            except (OSError, subprocess.SubprocessError):
                print("Unable to collect PHP worker diagnostics.", flush=True)
        assert st == 200 and r["status"] == "ok", (st, r)
        cert = f"/etc/hosting-panel/preview-tls/{domain}/cert.pem"
        out = subprocess.run(
            ["curl", "-sS", "--cacert", cert, "--resolve", f"{domain}:8444:127.0.0.1", f"https://{domain}:8444/hello.php"],
            capture_output=True, text=True, check=True,
        ).stdout
        assert out == "GATE4_OK", f"Expected GATE4_OK from zero-SSH PHP, got {out!r}"

        print(f"PASS: Gate 4 Native Account File Manager, security isolation, quota enforcement, and zero-SSH PHP enablement verified ({domain}).")
    finally:
        subprocess.run(["systemctl", "stop", svc_a], check=False)
        subprocess.run(["systemctl", "disable", svc_a], check=False)
        # Tear down only this disposable site's routing before releasing ownership.
        for folder in ("preview-sites", "preview-tls-conf"):
            pathlib.Path(f"/etc/hosting-panel/{folder}/{domain}.conf").unlink(missing_ok=True)
        subprocess.run(["systemctl", "reload", "bluecloude-preview-nginx.service"], check=True)
        api_req(port, ctx, "POST", "/api/v1/admin/hosting/assign", admin_cookie, admin_csrf, {"domain": domain, "user_id": 0})
        api_req(port, ctx, "POST", "/api/v1/admin/hosting/account", admin_cookie, admin_csrf, {"login": login_a, "max_sites": 0})
        api_req(port, ctx, "POST", "/api/v1/admin/hosting/account", admin_cookie, admin_csrf, {"login": login_b, "max_sites": 0})
        api_req(port, ctx, "POST", "/api/v1/admin/users/update", admin_cookie, admin_csrf, {"id": uid_a, "role": "user", "enabled": False})
        api_req(port, ctx, "POST", "/api/v1/admin/users/update", admin_cookie, admin_csrf, {"id": uid_b, "role": "user", "enabled": False})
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
