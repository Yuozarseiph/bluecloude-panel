#!/usr/bin/env python3
"""Live Ubuntu VM acceptance test for loopback-only MariaDB and cross-tenant SQL isolation."""
import json
import os
import importlib.util
import pathlib
import sqlite3
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
_fixture_spec = importlib.util.spec_from_file_location("qa_fixture", ROOT / "tests/check-qa-fixtures.py")
_fixture = importlib.util.module_from_spec(_fixture_spec)
_fixture_spec.loader.exec_module(_fixture)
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


def tenant_query(user: str, password: str, db: str, sql: str, tcp: bool = False) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["MYSQL_PWD"] = password
    return subprocess.run(
        ["mariadb", "--no-defaults", *(["--protocol=tcp", "--host=127.0.0.1", "--port=3306"] if tcp else ["--protocol=socket", "--socket=/run/mysqld/mysqld.sock"]), "-u", user, "--batch", "--skip-column-names", db, "-e", sql],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def main() -> int:
    if os.geteuid() != 0:
        print("Run as root on the Ubuntu VM.", file=sys.stderr)
        return 1

    global ACCT_A, ACCT_B
    ACCT_A, ACCT_B = _fixture.allocate("mariadb")

    # Verify MariaDB is active and bound loopback-only.
    ss = subprocess.run(["ss", "-H", "-ltn", "sport = :3306"], capture_output=True, text=True, check=True)
    addrs = [line.split()[3] for line in ss.stdout.splitlines() if line.strip()]
    assert addrs == ["127.0.0.1:3306"], f"Expected loopback-only 127.0.0.1:3306, got {addrs}"

    with tempfile.TemporaryDirectory(prefix="bc-mariadb-live-") as tmp:
        db_path = pathlib.Path(tmp) / "fixture.sqlite3"
        make_fixture_db(db_path)
        created_a = created_b = created_lookalike = False
        lookalike_db = f"bc_{ACCT_A}_axb"
        try:
            a = run_json([sys.executable, "-I", str(MANAGE), "create", str(ACCT_A), "a_b", "--db", str(db_path)])
            created_a = True
            b = run_json([sys.executable, "-I", str(MANAGE), "create", str(ACCT_B), "beta", "--db", str(db_path)])
            created_b = True
            assert a['host'] == b['host'] == 'localhost', 'Unexpected DB connection endpoint'
            if 'microsoft' in pathlib.Path('/proc/sys/kernel/osrelease').read_text().lower():
                print('NOTE: TCP tenant authentication not tested on WSL (host port may belong to Windows); local Unix socket is the supported application endpoint.')
            else:
                tcp = tenant_query(a['db_user'], a['password'], a['db_name'], 'SELECT 1;', tcp=True)
                assert tcp.returncode == 0 and tcp.stdout.strip() == '1', 'Native Linux TCP compatibility failed'

            # Verify exact escaped GRANT syntax (underscore escaped as \_, no wildcard).
            for host in ("localhost", "127.0.0.1"):
                grants = subprocess.run(
                    ["mariadb", "--no-defaults", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock", "--user=root", "--raw", "--batch", "--skip-column-names", "-e", f"SHOW GRANTS FOR '{a['db_user']}'@'{host}';"],
                    capture_output=True,
                    text=True,
                    check=True,
                ).stdout
                expected_escaped = a["db_name"].replace("_", r"\_")
                assert f"`{expected_escaped}`.*" in grants, f"Unescaped wildcard grant for {host}"
                assert "GRANT OPTION" not in grants and "FILE" not in grants, f"Excessive grant for {host}"

            # Create an adversarial lookalike schema (bc_999901_axb) that would match
            # an unescaped '_' wildcard in bc_999901_a_b!
            subprocess.run(
                [
                    "mariadb", "--no-defaults", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock", "--user=root",
                    "--batch",
                    "-e",
                    f"CREATE DATABASE `{lookalike_db}`; CREATE TABLE `{lookalike_db}`.trap (v VARCHAR(32)); INSERT INTO `{lookalike_db}`.trap VALUES ('secret');",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            created_lookalike = True

            # Tenant A can write and read its own database.
            ok = tenant_query(
                a["db_user"],
                a["password"],
                a["db_name"],
                "CREATE TABLE t (v VARCHAR(32)); INSERT INTO t VALUES ('ok'); SELECT v FROM t;",
            )
            assert ok.returncode == 0 and ok.stdout.strip() == "ok", f"Tenant A own query failed: {ok.stderr}"

            # Tenant A MUST be denied access to the underscore-wildcard lookalike schema!
            wildcard_probe = tenant_query(a["db_user"], a["password"], lookalike_db, "SELECT * FROM trap;")
            assert wildcard_probe.returncode != 0, "SECURITY FAILURE: Tenant A accessed underscore-wildcard lookalike schema!"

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

            # Client-side commands must not execute even with a valid SQL grant.
            # Use a private disposable marker; this direct CLI check is outside
            # systemd's filesystem sandbox, so the binary-mode protection itself
            # is tested rather than relying on a unit denying the write.
            marker = pathlib.Path(tmp) / 'client-command-must-not-run'
            imported = subprocess.run(
                [sys.executable, '-I', str(MANAGE), 'import', str(ACCT_A), 'a_b'],
                input=b"INSERT INTO t VALUES ('import-ok');\n", capture_output=True, timeout=60,
            )
            assert imported.returncode == 0, 'Valid SQL import failed'
            probe = subprocess.run(
                [sys.executable, '-I', str(MANAGE), 'import', str(ACCT_A), 'a_b'],
                input=(f"\\! touch {marker}\n").encode(), capture_output=True, timeout=60,
            )
            assert not marker.exists(), 'Client-side command executed'
            assert probe.returncode != 0, 'Client command input should fail'
            assert tenant_query(a['db_user'], a['password'], a['db_name'], "SELECT v FROM t WHERE v='import-ok';").stdout.strip() == 'import-ok'
            print('PASS: real SQL import and client-side command denial.')
            rotated = run_json([sys.executable, '-I', str(MANAGE), 'rotate', str(ACCT_A), 'a_b'])
            assert rotated['host'] == 'localhost' and rotated['password'] != a['password']
            assert tenant_query(a['db_user'], a['password'], a['db_name'], 'SELECT 1;').returncode != 0, 'Old password still accepted'
            new = tenant_query(rotated['db_user'], rotated['password'], rotated['db_name'], 'SELECT 1;')
            assert new.returncode == 0 and new.stdout.strip() == '1', 'Rotated password not accepted'
            print('PASS: rotated local socket credentials accepted; old password denied.')

            print(
                f"PASS: local Unix socket authentication, Linux loopback listener (127.0.0.1:3306), escaped GRANTs, lookalike wildcard denial "
                f"({a['db_name']} vs {lookalike_db}) and cross-tenant SQL isolation verified."
            )
        finally:
            if created_lookalike:
                subprocess.run(["mariadb", "--no-defaults", "--protocol=socket", "--socket=/run/mysqld/mysqld.sock", "--user=root", "--batch", "-e", f"DROP DATABASE IF EXISTS `{lookalike_db}`;"], check=False)
            if created_a:
                run_json([sys.executable, "-I", str(MANAGE), "drop", str(ACCT_A), "a_b", "--db", str(db_path)])
            if created_b:
                run_json([sys.executable, "-I", str(MANAGE), "drop", str(ACCT_B), "beta", "--db", str(db_path)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
