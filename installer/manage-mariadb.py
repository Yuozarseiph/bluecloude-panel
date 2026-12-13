#!/usr/bin/env python3
"""Create or drop isolated per-account MariaDB databases and least-privilege users."""
import argparse
import base64
import json
import os
import pathlib
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile

DEFAULT_DB = pathlib.Path("/var/lib/hosting-panel/panel.sqlite3")
SUFFIX_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,19}$")
IDENT_RE = re.compile(r"^bc_[0-9]+_[a-z0-9_]{1,20}$")
MAX_EXPORT_BYTES = 16 * 1024 * 1024
SOCKET = '/run/mysqld/mysqld.sock'
ADMIN_OPTIONS = ['--no-defaults', '--protocol=socket', f'--socket={SOCKET}', '--user=root']


def generate_password() -> str:
    alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return "".join(secrets.choice(alphabet) for _ in range(32))


def parse_sizes_output(stdout: str) -> dict[str, int]:
    sizes: dict[str, int] = {}
    for line in stdout.splitlines():
        parts = line.strip().split("\t")
        if len(parts) == 2 and IDENT_RE.match(parts[0]):
            sizes[parts[0]] = int(parts[1])
    return sizes


def die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    raise SystemExit(1)


def run_sql(sql: str) -> str:
    res = subprocess.run(
        ["mariadb", *ADMIN_OPTIONS, "--batch", "--skip-column-names"],
        input=sql,
        text=True,
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        die(f"MariaDB administrative command failed (exit {res.returncode}).")
    return res.stdout


def verify_credentials(ident: str, password: str) -> None:
    # Never hand out credentials that have not authenticated against the local
    # MariaDB server. Do not send tenant passwords to a TCP endpoint.
    with tempfile.NamedTemporaryFile(mode='w', encoding='ascii') as options:
        options.write(f"[client]\nuser={ident}\npassword={password}\n")
        options.flush()
        res = subprocess.run(
            ['mariadb', f'--defaults-file={options.name}', '--protocol=socket',
             f'--socket={SOCKET}', '--batch', '--skip-column-names', '--local-infile=0',
             '--', ident], input='SELECT CURRENT_USER(), DATABASE();\n', text=True,
            capture_output=True, timeout=10, check=False,
        )
    if res.returncode or res.stdout.strip() != f'{ident}@localhost\t{ident}':
        die('Managed database credential verification failed on the local Unix socket.')


def check_account_quota(db_path: pathlib.Path, account_id: int) -> None:
    if not db_path.is_file() or db_path.is_symlink():
        die(f"Invalid SQLite database path: {db_path}")
    uri = db_path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        row = conn.execute(
            "SELECT u.enabled, h.max_databases, "
            "(SELECT count(*) FROM hosting_databases d WHERE d.user_id = h.user_id) "
            "FROM hosting_accounts h JOIN users u ON u.id = h.user_id WHERE h.user_id = ?",
            (account_id,),
        ).fetchone()
    if row is None:
        die(f"Hosting account {account_id} not found.")
    enabled, max_dbs, used_dbs = row
    if not enabled:
        die(f"Hosting account {account_id} is disabled.")
    if used_dbs >= max_dbs:
        die(f"Database quota reached ({used_dbs}/{max_dbs}) for account {account_id}.")


def list_account_db_users(db_path: pathlib.Path, account_id: int, active_only: bool = False) -> list[str]:
    users: set[str] = set()
    pattern = rf"^bc_{account_id}_[a-z0-9][a-z0-9_]{{0,19}}$"
    out = run_sql(
        f"SELECT User FROM mysql.user WHERE User LIKE 'bc\\_{account_id}\\_%' "
        "AND Host IN ('localhost', '127.0.0.1') GROUP BY User;\n"
    )
    mysql_users = {line.strip() for line in out.splitlines() if line.strip() and len(line.strip()) <= 32 and re.fullmatch(pattern, line.strip())}
    sqlite_users: set[str] | None = None
    if db_path.is_file() and not db_path.is_symlink():
        uri = db_path.resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True) as conn:
            has_tbl = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hosting_databases'").fetchone()
            if has_tbl:
                sql = "SELECT db_user FROM hosting_databases WHERE user_id = ?"
                if active_only:
                    sql += " AND state = 'active'"
                rows = conn.execute(sql + " ORDER BY db_user", (account_id,)).fetchall()
                sqlite_users = {r[0] for r in rows if isinstance(r[0], str) and len(r[0]) <= 32 and re.fullmatch(pattern, r[0])}
    if active_only:
        users = sqlite_users if sqlite_users is not None else mysql_users
    else:
        users = mysql_users | (sqlite_users or set())
    return sorted(users)


def kill_account_connections(account_id: int) -> int:
    pid_out = run_sql(
        f"SELECT ID FROM information_schema.processlist WHERE USER LIKE 'bc\\_{account_id}\\_%';\n"
    )
    killed = 0
    for line in pid_out.splitlines():
        raw_id = line.strip()
        if not raw_id.isdigit():
            continue
        res = subprocess.run(
            ["mariadb", *ADMIN_OPTIONS, "--batch", "--skip-column-names"],
            input=f"KILL CONNECTION {int(raw_id)};\n",
            text=True,
            capture_output=True,
            check=False,
        )
        if res.returncode != 0 and "1094" not in res.stderr and "Unknown thread id" not in res.stderr:
            die(f"MariaDB KILL CONNECTION failed (exit {res.returncode}).")
        killed += 1
    return killed


def main() -> int:
    if os.geteuid() != 0:
        die("Run as root.")
    parser = argparse.ArgumentParser(description="Manage isolated per-account MariaDB databases.")
    parser.add_argument("action", choices=("create", "drop", "rotate", "sizes", "export", "import", "lock_account", "unlock_account"))
    parser.add_argument("account_id", type=int)
    parser.add_argument("suffix", nargs="?", default="")
    parser.add_argument("--db", type=pathlib.Path, default=DEFAULT_DB)
    parser.add_argument("--skip-quota", action="store_true")
    args = parser.parse_args()

    if args.action == "sizes":
        if args.account_id < 0 or args.account_id > 999999999:
            die("Account ID must be non-negative.")
        pattern = r"bc\_%" if args.account_id == 0 else rf"bc\_{args.account_id}\_%"
        sql = (
            "SELECT table_schema, COALESCE(SUM(data_length + index_length), 0) "
            f"FROM information_schema.tables WHERE table_schema LIKE '{pattern}' GROUP BY table_schema;\n"
        )
        out = run_sql(sql)
        print(json.dumps({"sizes": parse_sizes_output(out)}))
        return 0

    if args.action in ("lock_account", "unlock_account"):
        if args.account_id < 1 or args.account_id > 999999999:
            die("Account ID must be a positive integer.")
        active_only = args.action == "unlock_account"
        users = list_account_db_users(args.db, args.account_id, active_only=active_only)
        mode = "ACCOUNT LOCK" if args.action == "lock_account" else "ACCOUNT UNLOCK"
        if users:
            stmts = []
            for u in users:
                stmts.append(f"ALTER USER IF EXISTS '{u}'@'localhost' {mode};")
                stmts.append(f"ALTER USER IF EXISTS '{u}'@'127.0.0.1' {mode};")
            stmts.append("FLUSH PRIVILEGES;\n")
            run_sql("\n".join(stmts))
        if args.action == "lock_account":
            killed = kill_account_connections(args.account_id)
            print(json.dumps({"account_id": args.account_id, "locked_users": users, "killed_connections": killed}))
        else:
            print(json.dumps({"account_id": args.account_id, "unlocked_users": users}))
        return 0

    if args.account_id < 1 or args.account_id > 999999999:
        die("Account ID must be a positive integer.")
    if not SUFFIX_RE.match(args.suffix):
        die("Database suffix must match ^[a-z0-9][a-z0-9_]{0,19}$.")

    ident = f"bc_{args.account_id}_{args.suffix}"
    if len(ident) > 32 or not IDENT_RE.match(ident):
        die(f"Derived identifier exceeds 32 characters or is invalid: {ident}")

    if args.action == "create":
        if not args.skip_quota:
            check_account_quota(args.db, args.account_id)
        password = generate_password()
        # CRITICAL: In MariaDB database-level GRANT statements, unescaped '_'
        # acts as a single-character LIKE wildcard. Escape '_' as '\_'.
        escaped_db = ident.replace("_", r"\_")
        sql = (
            f"CREATE DATABASE `{ident}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;\n"
            f"CREATE USER '{ident}'@'localhost' IDENTIFIED BY '{password}';\n"
            f"CREATE USER '{ident}'@'127.0.0.1' IDENTIFIED BY '{password}';\n"
            f"GRANT ALL PRIVILEGES ON `{escaped_db}`.* TO '{ident}'@'localhost';\n"
            f"GRANT ALL PRIVILEGES ON `{escaped_db}`.* TO '{ident}'@'127.0.0.1';\n"
            "FLUSH PRIVILEGES;\n"
        )
        run_sql(sql)
        verify_credentials(ident, password)
        print(json.dumps({"db_name": ident, "db_user": ident, "host": "localhost", "password": password}))
        return 0

    if args.action == "rotate":
        password = generate_password()
        sql = (
            f"ALTER USER '{ident}'@'localhost' IDENTIFIED BY '{password}';\n"
            f"ALTER USER '{ident}'@'127.0.0.1' IDENTIFIED BY '{password}';\n"
            "FLUSH PRIVILEGES;\n"
        )
        run_sql(sql)
        verify_credentials(ident, password)
        print(json.dumps({"db_name": ident, "db_user": ident, "host": "localhost", "password": password}))
        return 0

    if args.action == "export":
        res = subprocess.run(
            ["mariadb-dump", *ADMIN_OPTIONS, "--single-transaction", "--routines", "--triggers", "--no-tablespaces", "--quick", "--", ident],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=55,
            check=False,
        )
        if res.returncode != 0:
            die(f"MariaDB dump failed: {res.stderr.decode('utf-8', 'replace').strip()}")
        if len(res.stdout) > MAX_EXPORT_BYTES:
            die("Export exceeds 16 MiB limit.")
        print(json.dumps({"db_name": ident, "size_bytes": len(res.stdout), "sql_base64": base64.b64encode(res.stdout).decode("ascii")}))
        return 0

    if args.action == "import":
        raw_sql = sys.stdin.buffer.read(MAX_EXPORT_BYTES + 1)
        if len(raw_sql) == 0 or len(raw_sql) > MAX_EXPORT_BYTES:
            die("SQL import must be between 1 byte and 16 MiB.")
        tmp_user = f"bc_imp_{secrets.token_hex(6)}"
        tmp_pw = generate_password()
        escaped_db = ident.replace("_", r"\_")
        try:
            run_sql(
                f"CREATE USER '{tmp_user}'@'localhost' IDENTIFIED BY '{tmp_pw}';\n"
                f"GRANT ALL PRIVILEGES ON `{escaped_db}`.* TO '{tmp_user}'@'localhost';\n"
                "FLUSH PRIVILEGES;\n"
            )
            # In noninteractive mode --binary-mode disables client-side commands
            # (including system/source). SQL grants alone do not sandbox a client.
            with tempfile.NamedTemporaryFile(mode='w', encoding='ascii') as options:
                options.write(f"[client]\nuser={tmp_user}\npassword={tmp_pw}\n")
                options.flush()
                res = subprocess.run(
                    ["mariadb", f"--defaults-file={options.name}", "--batch", "--binary-mode", "--local-infile=0", "--protocol=socket", f"--socket={SOCKET}", ident],
                    input=raw_sql, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=55, check=False,
                )
        finally:
            run_sql(f"DROP USER IF EXISTS '{tmp_user}'@'localhost';\nFLUSH PRIVILEGES;\n")
        if res.returncode != 0:
            die("SQL import failed.")
        print(json.dumps({"db_name": ident, "imported_bytes": len(raw_sql)}))
        return 0

    sql = (
        f"DROP USER IF EXISTS '{ident}'@'localhost';\n"
        f"DROP USER IF EXISTS '{ident}'@'127.0.0.1';\n"
        f"DROP DATABASE IF EXISTS `{ident}`;\n"
        "FLUSH PRIVILEGES;\n"
    )
    run_sql(sql)
    print(json.dumps({"db_name": ident, "db_user": ident, "dropped": True}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
