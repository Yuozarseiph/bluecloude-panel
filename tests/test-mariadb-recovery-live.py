#!/usr/bin/env python3
"""Live Ubuntu VM Preflight test:
1. MariaDB logical backup & restore drill on a disposable database.
2. API-to-MariaDB worker-down durable state recovery (failed & deleting states).
3. Isolated SQLite v0.5.22 (schema v7) -> v0.5.23 (schema v8) migration verification.
"""
import runpy
import http.client
import json
import os
import importlib.util
import pathlib
import secrets
import sqlite3
import ssl
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
_fixture_spec = importlib.util.spec_from_file_location("qa_fixture", ROOT / "tests/check-qa-fixtures.py")
_fixture = importlib.util.module_from_spec(_fixture_spec)
_fixture_spec.loader.exec_module(_fixture)
MANAGE = ROOT / "installer" / "manage-mariadb.py"
MIGRATIONS = ROOT / "panel-api" / "internal" / "storage" / "migrations"


def run_cmd(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    res = subprocess.run(cmd, capture_output=True, text=True, check=False, **kwargs)
    if res.returncode != 0:
        raise AssertionError(f"Command failed ({cmd}): {res.stderr}\n{res.stdout}")
    return res


def test_schema_v7_to_v8_upgrade() -> None:
    with tempfile.TemporaryDirectory(prefix="bc-upg-v7-v8-") as tmp:
        db_path = pathlib.Path(tmp) / "v7.sqlite3"
        with sqlite3.connect(db_path) as db:
            db.execute("PRAGMA foreign_keys = ON;")
            for name in (
                "0001_identity.sql",
                "0002_roles.sql",
                "0003_hosting.sql",
                "0004_hosting_layouts.sql",
                "0005_resource_limits.sql",
                "0006_disk_quotas.sql",
                "0007_databases.sql",
            ):
                db.executescript((MIGRATIONS / name).read_text(encoding="utf-8"))
            db.execute(
                "INSERT INTO users(login_name, role, password_hash, enabled, created_at, updated_at) "
                "VALUES ('upguser', 'user', 'hash', 1, 1, 1)"
            )
            uid = db.execute("SELECT id FROM users WHERE login_name='upguser'").fetchone()[0]
            db.execute("INSERT INTO hosting_accounts(user_id, max_sites, updated_at) VALUES (?, 2, 1)", (uid,))
            db.execute(
                "INSERT INTO hosting_databases(db_name, user_id, db_user, created_at) VALUES (?, ?, ?, 1)",
                (f"bc_{uid}_legacy", uid, f"bc_{uid}_legacy"),
            )
            # Apply v0.5.23 migration 0008
            db.executescript((MIGRATIONS / "0008_database_states.sql").read_text(encoding="utf-8"))
            state = db.execute("SELECT state FROM hosting_databases WHERE db_name=?", (f"bc_{uid}_legacy",)).fetchone()[0]
            assert state == "active", f"Expected migrated row state='active', got {state!r}"
            assert db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
    print("PASS: isolated v0.5.22 (schema v7) -> v0.5.23 (schema v8) migration preserves existing DB rows as active.")


def test_mariadb_backup_and_restore() -> None:
    acct_id, = _fixture.allocate("recovery")
    suffix = "bak"
    db_name = f"bc_{acct_id}_{suffix}"
    with tempfile.TemporaryDirectory(prefix="bc-mdb-bak-") as tmp:
        dump_file = pathlib.Path(tmp) / "dump.sql"
        created = False
        try:
            out = json.loads(
                run_cmd([sys.executable, "-I", str(MANAGE), "create", str(acct_id), suffix, "--skip-quota"]).stdout
            )
            created = True
            env = os.environ.copy()
            env["MYSQL_PWD"] = out["password"]
            run_cmd(
                [
                    "mariadb",
                    "--no-defaults", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock",
                    "-u",
                    out["db_user"],
                    db_name,
                    "-e",
                    "CREATE TABLE items (v VARCHAR(32)); INSERT INTO items VALUES ('restored-ok');",
                ],
                env=env,
            )
            dump = run_cmd(["mariadb-dump", "--no-defaults", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock", "--user=root", "--single-transaction", "--databases", db_name]).stdout
            dump_file.write_text(dump, encoding="utf-8")
            os.chmod(dump_file, 0o600)

            run_cmd([sys.executable, "-I", str(MANAGE), "drop", str(acct_id), suffix])
            # Restore logical dump into MariaDB
            run_cmd(["mariadb", "--no-defaults", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock", "--user=root"], input=dump_file.read_text(encoding="utf-8"))
            val = run_cmd(
                ["mariadb", "--no-defaults", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock", "--user=root", "--batch", "--skip-column-names", db_name, "-e", "SELECT v FROM items;"]
            ).stdout.strip()
            assert val == "restored-ok", f"Unexpected restored value: {val!r}"
            print(f"PASS: MariaDB logical backup and restore verified ({db_name}).")
        finally:
            if created:
                subprocess.run([sys.executable, "-I", str(MANAGE), "drop", str(acct_id), suffix], check=False, capture_output=True)


def api_req(port: int, ctx: ssl.SSLContext, method: str, path: str, cookie: str = "", csrf: str = "", body: dict | None = None):
    conn = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=30)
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


def test_worker_down_recovery() -> None:
    port = int(pathlib.Path("/etc/hosting-panel/port").read_text(encoding="utf-8").strip())
    ctx = ssl.create_default_context(cafile="/etc/hosting-panel/tls/cert.pem")
    qa_auth = runpy.run_path(str(pathlib.Path(__file__).with_name('qa_credentials.py')))
    admin_user, admin_pw = qa_auth['credentials']()

    st, data, sc = qa_auth['retry_login'](lambda: api_req(port, ctx, "POST", "/api/v1/auth/login", body={"login": admin_user, "password": admin_pw}))
    assert st == 200, f"Admin login failed: {st} {data}"
    cookie = sc.split(";", 1)[0]
    st, sess, _ = api_req(port, ctx, "GET", "/api/v1/auth/session", cookie)
    assert st == 200 and "csrf_token" in sess, f"Session read failed: {st} {sess}"
    csrf = sess["csrf_token"]

    qa_login = "qa-dbrec-" + secrets.token_hex(4)
    qa_pw = "RecoveryTestPass-" + secrets.token_hex(8)
    st, udata, _ = api_req(
        port, ctx, "POST", "/api/v1/admin/users/create", cookie, csrf, {"login": qa_login, "role": "user", "password": qa_pw}
    )
    assert st == 201, f"Create QA user failed: {st} {udata}"
    uid = udata["id"]
    st, _, _ = api_req(
        port, ctx, "POST", "/api/v1/admin/hosting/account", cookie, csrf, {"login": qa_login, "max_sites": 1, "max_databases": 2}
    )
    assert st == 200, f"Enable hosting account failed: {st}"

    db_fail = f"bc_{uid}_fail1"
    db_del = f"bc_{uid}_del1"
    try:
        # 1. Stop worker socket -> create must return 503 and retain row in state='failed'
        run_cmd(["systemctl", "stop", "bluecloude-mariadb.socket"])
        st, _, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/databases/create", cookie, csrf, {"user_id": uid, "suffix": "fail1"})
        assert st == 503, f"Expected 503 when worker stopped, got {st}"
        st, listing, _ = api_req(port, ctx, "GET", "/api/v1/admin/hosting/databases", cookie)
        assert st == 200
        row = next((r for r in listing["databases"] if r["db_name"] == db_fail), None)
        assert row is not None and row["state"] == "failed", f"Expected retained failed row: {listing}"

        # Restart worker -> delete cleans up the failed row
        run_cmd(["systemctl", "start", "bluecloude-mariadb.socket"])
        st, _, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/databases/delete", cookie, csrf, {"db_name": db_fail})
        assert st == 200, f"Expected 200 cleaning up failed row, got {st}"

        # 2. Create real DB (active) -> stop worker -> delete must return 503 and retain row in state='deleting'
        st, created, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/databases/create", cookie, csrf, {"user_id": uid, "suffix": "del1"})
        assert st == 201 and created["db_name"] == db_del, f"Create failed: {st} {created}"
        run_cmd(["systemctl", "stop", "bluecloude-mariadb.socket"])
        st, _, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/databases/delete", cookie, csrf, {"db_name": db_del})
        assert st == 503, f"Expected 503 on delete while worker stopped, got {st}"
        st, listing, _ = api_req(port, ctx, "GET", "/api/v1/admin/hosting/databases", cookie)
        row2 = next((r for r in listing["databases"] if r["db_name"] == db_del), None)
        assert row2 is not None and row2["state"] == "deleting", f"Expected retained deleting row: {listing}"

        # Restart worker -> retry delete completes cleanly in both SQLite and MariaDB
        run_cmd(["systemctl", "start", "bluecloude-mariadb.socket"])
        st, _, _ = api_req(port, ctx, "POST", "/api/v1/admin/hosting/databases/delete", cookie, csrf, {"db_name": db_del})
        assert st == 200, f"Expected 200 on delete retry, got {st}"
        exists = run_cmd(
            ["mariadb", "--no-defaults", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock", "--user=root", "--batch", "--skip-column-names", "-e", f"SHOW DATABASES LIKE '{db_del}';"]
        ).stdout.strip()
        assert exists == "", f"Database {db_del} still exists in MariaDB after delete retry!"
        print("PASS: API-to-MariaDB worker-down recovery (failed & deleting states) verified end-to-end.")
    finally:
        subprocess.run(["systemctl", "start", "bluecloude-mariadb.socket"], check=False)
        api_req(port, ctx, "POST", "/api/v1/admin/hosting/account", cookie, csrf, {"login": qa_login, "max_sites": 0})
        api_req(port, ctx, "POST", "/api/v1/admin/users/update", cookie, csrf, {"id": uid, "role": "user", "enabled": False})


def main() -> int:
    if os.geteuid() != 0:
        print("Run as root on the Ubuntu VM.", file=sys.stderr)
        return 1
    test_schema_v7_to_v8_upgrade()
    test_mariadb_backup_and_restore()
    test_worker_down_recovery()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
