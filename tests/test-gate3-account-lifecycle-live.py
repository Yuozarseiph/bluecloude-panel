#!/usr/bin/env python3
"""Live Ubuntu VM Gate 3 acceptance test:
Verifies automatic Linux UID/GID, /home/bcacct-<id>, and systemd cgroup v2 slice
provisioning on hosting account creation, plus automatic live kernel slice
propagation when the hosting package is updated.
"""
import runpy
import http.client
import json
import os
import pathlib
import pwd
import secrets
import ssl
import subprocess
import sys
import tempfile
import time


def api_req(port: int, ctx: ssl.SSLContext, method: str, path: str, cookie: str = "", csrf: str = "", body: dict | None = None):
    conn = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=45)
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


def probe_slice_limits(slice_unit: str) -> tuple[int, int, int]:
    code = (
        "import json, pathlib; "
        "rel = pathlib.Path('/proc/self/cgroup').read_text().strip().split(':', 2)[2].lstrip('/'); "
        "sl = (pathlib.Path('/sys/fs/cgroup') / rel).parent; "
        "print(json.dumps({"
        "'cpu_max': (sl / 'cpu.max').read_text().strip(), "
        "'memory_max': (sl / 'memory.max').read_text().strip(), "
        "'pids_max': (sl / 'pids.max').read_text().strip()"
        "}))"
    )
    res = subprocess.run(
        ["systemd-run", "--wait", "--pipe", "--quiet", f"--slice={slice_unit}", sys.executable, "-I", "-c", code],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(res.stdout)
    q, p = data["cpu_max"].split()
    return round(100.0 * int(q) / int(p)), int(data["memory_max"]), int(data["pids_max"])


def main() -> int:
    if os.geteuid() != 0:
        print("Run as root on the Ubuntu VM.", file=sys.stderr)
        return 1

    port = int(pathlib.Path("/etc/hosting-panel/port").read_text(encoding="utf-8").strip())
    ctx = ssl.create_default_context(cafile="/etc/hosting-panel/tls/cert.pem")
    qa_auth = runpy.run_path(str(pathlib.Path(__file__).with_name('qa_credentials.py')))
    admin_user, admin_pw = qa_auth['credentials']()

    st, _, sc = qa_auth['retry_login'](lambda: api_req(port, ctx, "POST", "/api/v1/auth/login", body={"login": admin_user, "password": admin_pw}))
    assert st == 200, f"Login failed: {st}"
    cookie = sc.split(";", 1)[0]
    st, sess, _ = api_req(port, ctx, "GET", "/api/v1/auth/session", cookie)
    assert st == 200
    csrf = sess["csrf_token"]

    tag = secrets.token_hex(4)
    pkg_name = f"gate3-{tag}"
    qa_login = f"qa-g3-{tag}"
    qa_pw = f"Gate3TestPass-{secrets.token_hex(8)}"

    st, _, _ = api_req(
        port, ctx, "POST", "/api/v1/admin/hosting/package", cookie, csrf,
        {
            "name": pkg_name,
            "max_sites": 3,
            "cpu_quota_percent": 80,
            "memory_max_mb": 192,
            "tasks_max": 40,
            "disk_quota_mb": 512,
            "inode_quota": 5000,
            "max_databases": 2,
        },
    )
    assert st == 200, f"Package create failed: {st}"

    st, udata, _ = api_req(
        port, ctx, "POST", "/api/v1/admin/users/create", cookie, csrf,
        {"login": qa_login, "role": "user", "password": qa_pw},
    )
    assert st == 201, f"User create failed: {st} {udata}"
    uid = udata["id"]
    linux_user = f"bcacct-{uid}"
    home_dir = pathlib.Path("/home") / linux_user
    slice_unit = f"bluecloude-acct-{uid}.slice"
    terminated = False
    domain = f"g3-{tag}.test"
    db_name = ""

    def db_login_works(user: str, pw: str, db: str) -> bool:
        with tempfile.NamedTemporaryFile("w", encoding="ascii") as opt:
            opt.write(f"[client]\nuser={user}\npassword={pw}\n")
            opt.flush()
            res = subprocess.run(
                ["mariadb", f"--defaults-file={opt.name}", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock", "--batch", "--skip-column-names", "--", db],
                input="SELECT 1;\n",
                text=True,
                capture_output=True,
                check=False,
                timeout=10,
            )
        return res.returncode == 0 and res.stdout.strip() == "1"

    try:
        # 1. Assign package to account -> MUST automatically provision Linux user, /home/bcacct-<uid>, and cgroup slice!
        st, body, _ = api_req(
            port, ctx, "POST", "/api/v1/admin/hosting/account", cookie, csrf,
            {"login": qa_login, "package_name": pkg_name},
        )
        assert st == 200, f"Account enable failed: {st} {body}"

        pw_ent = pwd.getpwnam(linux_user)
        assert pw_ent.pw_dir == str(home_dir), pw_ent
        assert home_dir.is_dir() and not home_dir.is_symlink(), f"Missing home: {home_dir}"

        cpu, mem, tasks = probe_slice_limits(slice_unit)
        assert (cpu, mem, tasks) == (80, 192 * 1024 * 1024, 40), f"Initial slice mismatch: {(cpu, mem, tasks)}"

        # 2. Update package limits -> MUST automatically propagate to the live kernel cgroup slice!
        st, body, _ = api_req(
            port, ctx, "POST", "/api/v1/admin/hosting/package", cookie, csrf,
            {
                "name": pkg_name,
                "max_sites": 3,
                "cpu_quota_percent": 125,
                "memory_max_mb": 256,
                "tasks_max": 64,
                "disk_quota_mb": 1024,
                "inode_quota": 10000,
                "max_databases": 3,
            },
        )
        assert st == 200, f"Package update failed: {st} {body}"

        cpu2, mem2, tasks2 = probe_slice_limits(slice_unit)
        assert (cpu2, mem2, tasks2) == (125, 256 * 1024 * 1024, 64), f"Propagated slice mismatch: {(cpu2, mem2, tasks2)}"

        # 3. DB-aware hosting suspension & resume on a native domain + MariaDB account
        st, dom_res, _ = api_req(
            port, ctx, "POST", "/api/v1/admin/hosting/domains", cookie, csrf,
            {"action": "create", "domain": domain, "user_id": uid, "primary": True, "mode": "php"},
        )
        assert st == 201, f"Managed domain create failed: {st} {dom_res}"
        st, db_creds, _ = api_req(
            port, ctx, "POST", "/api/v1/admin/hosting/databases/create", cookie, csrf,
            {"user_id": uid, "suffix": "life"},
        )
        assert st == 201, f"DB create failed: {st} {db_creds}"
        db_name = db_creds["db_name"]
        assert db_login_works(db_creds["db_user"], db_creds["password"], db_name), "Initial tenant DB login failed"

        st, inv, _ = api_req(port, ctx, "GET", "/api/v1/admin/hosting", cookie)
        assert st == 200
        acct = next(a for a in inv["accounts"] if a["user_id"] == uid)
        assert acct["lifecycle_eligible"], acct

        st, lres, _ = api_req(
            port, ctx, "POST", "/api/v1/admin/hosting/lifecycle", cookie, csrf,
            {"user_id": uid, "revision": acct["lifecycle_revision"], "action": "suspend"},
        )
        assert st == 202, f"Lifecycle suspend failed: {st} {lres}"
        deadline = time.monotonic() + 30
        while True:
            st, inv, _ = api_req(port, ctx, "GET", "/api/v1/admin/hosting", cookie)
            assert st == 200
            acct = next(a for a in inv["accounts"] if a["user_id"] == uid)
            if acct["lifecycle_state"] == "suspended":
                break
            assert time.monotonic() < deadline, f"Suspend timed out: {acct}"
            time.sleep(0.5)
        assert not db_login_works(db_creds["db_user"], db_creds["password"], db_name), "Suspended tenant DB user still accepted login"

        st, lres, _ = api_req(
            port, ctx, "POST", "/api/v1/admin/hosting/lifecycle", cookie, csrf,
            {"user_id": uid, "revision": acct["lifecycle_revision"], "action": "resume"},
        )
        assert st == 202, f"Lifecycle resume failed: {st} {lres}"
        deadline = time.monotonic() + 30
        while True:
            st, inv, _ = api_req(port, ctx, "GET", "/api/v1/admin/hosting", cookie)
            assert st == 200
            acct = next(a for a in inv["accounts"] if a["user_id"] == uid)
            if acct["lifecycle_state"] == "active":
                break
            assert time.monotonic() < deadline, f"Resume timed out: {acct}"
            time.sleep(0.5)
        assert db_login_works(db_creds["db_user"], db_creds["password"], db_name), "Resumed tenant DB user password/unlock broken"

        # 4. Coordinated full account termination (domains + MariaDB + PHP-FPM + slice + Linux UID/home + backups)
        st, tres, _ = api_req(
            port, ctx, "POST", "/api/v1/admin/hosting/account/terminate", cookie, csrf,
            {"user_id": uid, "confirm_login": qa_login},
        )
        assert st == 200, f"Account terminate failed: {st} {tres}"
        terminated = True
        assert not home_dir.exists() and not home_dir.is_symlink(), f"Home still present: {home_dir}"
        assert not (pathlib.Path("/var/lib/hosting-panel-homes") / f"{uid}.json").exists()
        assert not (pathlib.Path("/etc/systemd/system") / slice_unit).exists()
        assert not (pathlib.Path("/etc/bluecloude-php-accounts") / linux_user).exists()
        try:
            pwd.getpwnam(linux_user)
            raise AssertionError(f"Linux user {linux_user} still present")
        except KeyError:
            pass
        assert not db_login_works(db_creds["db_user"], db_creds["password"], db_name), "Terminated DB still accessible"
        st, inv, _ = api_req(port, ctx, "GET", "/api/v1/admin/hosting", cookie)
        assert st == 200 and not any(a["user_id"] == uid for a in inv["accounts"]), "Terminated account still in inventory"

        print(
            f"PASS: Gate 3 provisioning, package propagation, DB-aware suspend/resume, & full termination verified "
            f"({linux_user}, {home_dir}, {slice_unit}, {db_name})."
        )
    finally:
        if not terminated:
            if db_name:
                api_req(port, ctx, "POST", "/api/v1/admin/hosting/databases/delete", cookie, csrf, {"db_name": db_name})
            st_d, doms_res, _ = api_req(port, ctx, "GET", "/api/v1/admin/hosting/domains", cookie)
            if st_d == 200:
                for d_row in doms_res.get("domains", []):
                    if d_row.get("user_id") == uid:
                        api_req(port, ctx, "POST", "/api/v1/admin/hosting/domains", cookie, csrf, {"action": "delete", "domain": d_row["domain"], "generation": d_row["generation"]})
            api_req(port, ctx, "POST", "/api/v1/admin/hosting/account", cookie, csrf, {"login": qa_login, "max_sites": 0})
            subprocess.run(["userdel", linux_user], check=False, capture_output=True)
            subprocess.run(["groupdel", linux_user], check=False, capture_output=True)
            if home_dir.is_dir() and not home_dir.is_symlink():
                subprocess.run(["rm", "-rf", "--", str(home_dir)], check=False)
            reg = pathlib.Path("/var/lib/hosting-panel-homes") / f"{uid}.json"
            if reg.exists():
                reg.unlink()
        api_req(port, ctx, "POST", "/api/v1/admin/hosting/package/delete", cookie, csrf, {"name": pkg_name})
        api_req(port, ctx, "POST", "/api/v1/admin/users/update", cookie, csrf, {"id": uid, "role": "user", "enabled": False})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
