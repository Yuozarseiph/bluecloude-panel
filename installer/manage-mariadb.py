#!/usr/bin/env python3
"""Create or drop isolated per-account MariaDB databases and least-privilege users."""
import argparse
import json
import os
import pathlib
import re
import secrets
import sqlite3
import subprocess
import sys

DEFAULT_DB = pathlib.Path("/var/lib/hosting-panel/panel.sqlite3")
SUFFIX_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,19}$")
IDENT_RE = re.compile(r"^bc_[0-9]+_[a-z0-9_]{1,20}$")


def die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    raise SystemExit(1)


def run_sql(sql: str) -> None:
    res = subprocess.run(
        ["mariadb", "--batch", "--skip-column-names"],
        input=sql,
        text=True,
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        die(f"MariaDB command failed: {res.stderr.strip() or res.stdout.strip()}")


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
    parser.add_argument("action", choices=("create", "drop"))
    parser.add_argument("account_id", type=int)
    parser.add_argument("suffix")
    parser.add_argument("--db", type=pathlib.Path, default=DEFAULT_DB)
    parser.add_argument("--skip-quota", action="store_true")
    args = parser.parse_args()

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
        # Alphanumeric-only token avoids SQL quoting edge cases completely.
        alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        password = "".join(secrets.choice(alphabet) for _ in range(32))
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
        print(json.dumps({"db_name": ident, "db_user": ident, "host": "127.0.0.1", "password": password}))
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
