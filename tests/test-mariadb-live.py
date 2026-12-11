#!/usr/bin/env python3
"""Live Ubuntu VM acceptance test for loopback-only MariaDB and cross-tenant SQL isolation."""
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
MANAGE = ROOT / "installer" / "manage-mariadb.py"
ACCT_A = 999901
ACCT_B = 999902


def run_json(cmd: list[str]) -> dict:
    res = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if res.returncode != 0:
        raise AssertionError(f"Command failed ({cmd}): {res.stderr}\n{res.stdout}")
    return json.loads(res.stdout)


def make_fixture_db(path: pathlib.Path) -> None:
    with sqlite3.connect(path) as db:
        db.executescript(
            """
            CREATE TABLE users (id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL);
            CREATE TABLE hosting_accounts (user_id INTEGER PRIMARY KEY, max_databases INTEGER NOT NULL);
            CREATE TABLE hosting_databases (db_name TEXT PRIMARY KEY, user_id INTEGER NOT NULL);
            """
        )
        for uid in (ACCT_A, ACCT_B):
            db.execute("INSERT INTO users(id, enabled) VALUES (?, 1)", (uid,))
            db.execute("INSERT INTO hosting_accounts(user_id, max_databases) VALUES (?, 2)", (uid,))


def tenant_query(user: str, password: str, db: str, sql: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["MYSQL_PWD"] = password
    return subprocess.run(
        ["mariadb", "-h", "127.0.0.1", "-u", user, "--batch", "--skip-column-names", db, "-e", sql],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def main() -> int:
    if os.geteuid() != 0:
        print("Run as root on the Ubuntu VM.", file=sys.stderr)
        return 1

    # Verify MariaDB is active and bound loopback-only.
    ss = subprocess.run(["ss", "-H", "-ltn", "sport = :3306"], capture_output=True, text=True, check=True)
    addrs = [line.split()[3] for line in ss.stdout.splitlines() if line.strip()]
    assert addrs == ["127.0.0.1:3306"], f"Expected loopback-only 127.0.0.1:3306, got {addrs}"

    with tempfile.TemporaryDirectory(prefix="bc-mariadb-live-") as tmp:
        db_path = pathlib.Path(tmp) / "fixture.sqlite3"
        make_fixture_db(db_path)
        created_a = created_b = False
        try:
            a = run_json([sys.executable, "-I", str(MANAGE), "create", str(ACCT_A), "alpha", "--db", str(db_path)])
            created_a = True
            b = run_json([sys.executable, "-I", str(MANAGE), "create", str(ACCT_B), "beta", "--db", str(db_path)])
            created_b = True

            # Tenant A can write and read its own database.
            ok = tenant_query(
                a["db_user"],
                a["password"],
                a["db_name"],
                "CREATE TABLE t (v VARCHAR(32)); INSERT INTO t VALUES ('ok'); SELECT v FROM t;",
            )
            assert ok.returncode == 0 and ok.stdout.strip() == "ok", f"Tenant A own query failed: {ok.stderr}"

            # Tenant B can write its own database.
            ok_b = tenant_query(
                b["db_user"],
                b["password"],
                b["db_name"],
                "CREATE TABLE secret (v VARCHAR(32)); INSERT INTO secret VALUES ('tenant-b');",
            )
            assert ok_b.returncode == 0, f"Tenant B own query failed: {ok_b.stderr}"

            # Tenant A MUST be denied access to Tenant B's database and to mysql.user.
            cross = tenant_query(a["db_user"], a["password"], b["db_name"], "SELECT * FROM secret;")
            assert cross.returncode != 0, "SECURITY FAILURE: Tenant A read Tenant B database!"
            sysdb = tenant_query(a["db_user"], a["password"], a["db_name"], "SELECT user FROM mysql.user;")
            assert sysdb.returncode != 0, "SECURITY FAILURE: Tenant A read mysql.user!"

            print(
                f"PASS: MariaDB loopback-only (127.0.0.1:3306) and cross-tenant SQL isolation verified "
                f"({a['db_name']} vs {b['db_name']})."
            )
        finally:
            if created_a:
                run_json([sys.executable, "-I", str(MANAGE), "drop", str(ACCT_A), "alpha", "--db", str(db_path)])
            if created_b:
                run_json([sys.executable, "-I", str(MANAGE), "drop", str(ACCT_B), "beta", "--db", str(db_path)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
