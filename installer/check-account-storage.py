#!/usr/bin/env python3
"""Measure real allocated/logical disk bytes and inodes for a hosting account home."""
import argparse
import json
import os
import pathlib
import sqlite3
import subprocess
import sys

DEFAULT_DB = pathlib.Path("/var/lib/hosting-panel/panel.sqlite3")
DEFAULT_HOME_BASE = pathlib.Path("/home")


def die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    raise SystemExit(1)


def read_storage_quotas(db_path: pathlib.Path, account_id: int) -> tuple[int, int]:
    if not db_path.is_file() or db_path.is_symlink():
        die(f"Invalid SQLite database path: {db_path}")
    uri = db_path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        row = conn.execute(
            "SELECT u.enabled, h.disk_quota_mb, h.inode_quota "
            "FROM hosting_accounts h JOIN users u ON u.id = h.user_id "
            "WHERE h.user_id = ?",
            (account_id,),
        ).fetchone()
    if row is None:
        die(f"Hosting account {account_id} not found.")
    enabled, disk_mb, inode_quota = row
    if not enabled:
        die(f"Hosting account {account_id} is disabled.")
    if not (64 <= disk_mb <= 1048576 and 500 <= inode_quota <= 10000000):
        die(f"Account {account_id} storage quotas out of bounds: disk_mb={disk_mb} inode_quota={inode_quota}")
    return int(disk_mb), int(inode_quota)


def detect_fs_quota_support(path: pathlib.Path) -> bool:
    res = subprocess.run(
        ["findmnt", "-no", "OPTIONS", "-T", str(path)],
        check=False,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return False
    opts = {o.split("=")[0].strip() for o in res.stdout.strip().split(",") if o.strip()}
    return bool(opts & {"usrquota", "usrjquota", "grpquota", "prjquota", "quota"})


def measure_tree(root: pathlib.Path) -> tuple[int, int, int]:
    """Return (allocated_bytes, logical_bytes, inode_count) without following symlinks or crossing mounts."""
    st_root = os.lstat(root)
    if not os.path.isdir(root) or os.path.islink(root):
        die(f"Invalid home directory: {root}")
    root_dev = st_root.st_dev
    seen_inodes: set[tuple[int, int]] = {(st_root.st_dev, st_root.st_ino)}
    allocated = st_root.st_blocks * 512
    logical = 0
    stack = [root]

    while stack:
        current = stack.pop()
        with os.scandir(current) as it:
            for entry in it:
                st = entry.stat(follow_symlinks=False)
                if st.st_dev != root_dev:
                    continue
                key = (st.st_dev, st.st_ino)
                if key not in seen_inodes:
                    seen_inodes.add(key)
                    allocated += st.st_blocks * 512
                    if entry.is_file(follow_symlinks=False):
                        logical += st.st_size
                if entry.is_dir(follow_symlinks=False):
                    stack.append(pathlib.Path(entry.path))

    return allocated, logical, len(seen_inodes)


def main() -> int:
    if os.geteuid() != 0:
        die("Run as root.")
    parser = argparse.ArgumentParser(description="Check real disk and inode usage against account quotas.")
    parser.add_argument("account_id", type=int)
    parser.add_argument("--db", type=pathlib.Path, default=DEFAULT_DB)
    parser.add_argument("--home-base", type=pathlib.Path, default=DEFAULT_HOME_BASE)
    args = parser.parse_args()
    if args.account_id < 1 or args.account_id > 999999999:
        die("Account ID must be a positive integer.")

    disk_mb, inode_quota = read_storage_quotas(args.db, args.account_id)
    home = args.home_base / f"bcacct-{args.account_id}"
    if not home.exists() or home.is_symlink() or not home.is_dir():
        print(
            json.dumps(
                {
                    "account_id": args.account_id,
                    "home": str(home),
                    "provisioned": False,
                    "disk_quota_bytes": disk_mb * 1024 * 1024,
                    "inode_quota": inode_quota,
                    "kernel_quota_enforced": False,
                }
            )
        )
        return 0

    allocated, logical, inodes = measure_tree(home)
    disk_quota_bytes = disk_mb * 1024 * 1024
    print(
        json.dumps(
            {
                "account_id": args.account_id,
                "home": str(home),
                "provisioned": True,
                "allocated_bytes": allocated,
                "logical_bytes": logical,
                "inodes_used": inodes,
                "disk_quota_bytes": disk_quota_bytes,
                "inode_quota": inode_quota,
                "over_disk_quota": allocated > disk_quota_bytes,
                "over_inode_quota": inodes > inode_quota,
                "kernel_quota_enforced": detect_fs_quota_support(home),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
