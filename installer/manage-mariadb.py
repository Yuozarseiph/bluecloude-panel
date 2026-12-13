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


def main() -> int:
    if os.geteuid() != 0:
        die("Run as root.")
    parser = argparse.ArgumentParser(description="Manage isolated per-account MariaDB databases.")
    parser.add_argument("action", choices=("create", "drop", "rotate", "sizes", "export", "import"))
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
