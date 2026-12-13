#!/usr/bin/env python3
"""Measure real allocated/logical disk bytes and inodes for a hosting account home."""
import argparse
import ctypes
import platform
import pwd
import json
import os
import pathlib
import shutil
import sqlite3
import stat
import subprocess
import sys
import time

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


class QuotaRecord(ctypes.Structure):
    # Linux UAPI struct if_dqblk, quota block units are 1024 bytes.
    _fields_ = [(name, ctypes.c_uint64) for name in (
        "bhard", "bsoft", "space", "ihard", "isoft", "inodes", "btime", "itime"
    )] + [("valid", ctypes.c_uint32)]


def kernel_quota_record(path: pathlib.Path, uid: int) -> QuotaRecord:
    # quotactl_fd addresses the filesystem containing an open directory; no
    # device node needs exposing to a PrivateDevices systemd worker.
    # Limit support to the reviewed 64-bit Linux ABIs; fail closed elsewhere.
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "aarch64") or ctypes.sizeof(ctypes.c_void_p) != 8:
        raise OSError("Unsupported quota readback ABI")
    libc = ctypes.CDLL(None, use_errno=True)
    syscall = libc.syscall
    syscall.restype = ctypes.c_long
    record = QuotaRecord()
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        # __NR_quotactl_fd=443, QCMD(Q_GETQUOTA, USRQUOTA)=0x80000700.
        if syscall(ctypes.c_long(443), ctypes.c_uint(fd), ctypes.c_uint(0x80000700), ctypes.c_uint(uid), ctypes.byref(record)) != 0:
            err = ctypes.get_errno()
            raise OSError(err, "Kernel quota readback failed")
        return record
    finally:
        os.close(fd)


def verify_kernel_user_quota(path: pathlib.Path, account_id: int, disk_mb: int, inode_quota: int) -> bool:
    if not (64 <= disk_mb <= 1048576 and 500 <= inode_quota <= 10000000):
        return False
    try:
        acct = f"bcacct-{account_id}"
        pw = pwd.getpwnam(acct)
        info = path.lstat()
        if (pw.pw_uid < 1000 or pw.pw_dir != str(path) or pw.pw_gecos != f"BlueCloude managed account {account_id}"
                or not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_gid != pw.pw_gid):
            return False
        res = subprocess.run(["findmnt", "-no", "TARGET,OPTIONS", "-T", str(path)], check=False,
                             capture_output=True, text=True, timeout=5)
        if res.returncode != 0 or len(res.stdout.splitlines()) != 1:
            return False
        parts = res.stdout.strip().split(None, 1)
        if len(parts) != 2 or not ({o.split("=")[0] for o in parts[1].split(",")} & {"usrquota", "usrjquota", "quota"}):
            return False
        quotaon = shutil.which("quotaon") or "/usr/sbin/quotaon"
        status = subprocess.run([quotaon, "-pu", parts[0]], check=False, capture_output=True,
                                text=True, timeout=5, env={**os.environ, "LC_ALL": "C"})
        if "is on" not in status.stdout or "is off" in status.stdout:
            return False
        q = kernel_quota_record(path, pw.pw_uid)
        return (q.valid & 5 == 5 and q.bhard == q.bsoft == disk_mb * 1024
                and q.ihard == q.isoft == inode_quota)
    except (OSError, KeyError, ValueError, subprocess.SubprocessError):
        return False


DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
MAX_SCAN_ENTRIES = 1_000_000
MAX_SCAN_SECONDS = 20
MAX_SCAN_DEPTH = 64


def measure_tree(root: pathlib.Path, *, deduplicate=True, reject_mounts=False) -> tuple[int, int, int]:
    """Count allocated/logical bytes and inodes with pinned no-follow directory FDs.

    This is accounting, not kernel enforcement or an atomic snapshot. Refuse
    partial scans on IO errors, concurrent directory replacement or scan limits.
    """
    root_fd = os.open(root, DIR_FLAGS)
    try:
        initial = os.fstat(root_fd)
        seen = {(initial.st_dev, initial.st_ino)}
        allocated, logical, inodes = initial.st_blocks * 512, 0, 1
        visited = 1
        deadline = time.monotonic() + MAX_SCAN_SECONDS

        def visit(fd, depth):
            nonlocal allocated, logical, inodes, visited
            if depth > MAX_SCAN_DEPTH:
                raise ValueError("Storage scan depth exceeded")
            with os.scandir(fd) as entries:
                for entry in entries:
                    visited += 1
                    if visited % 256 == 0 and time.monotonic() > deadline:
                        raise ValueError("Storage scan time limit exceeded")
                    if visited > MAX_SCAN_ENTRIES:
                        raise ValueError("Storage scan entry limit exceeded")
                    info = os.stat(entry.name, dir_fd=fd, follow_symlinks=False)
                    if info.st_dev != initial.st_dev:
                        if reject_mounts:
                            raise ValueError("Storage scan crosses filesystem")
                        continue
                    key = (info.st_dev, info.st_ino)
                    if key not in seen or not deduplicate:
                        allocated += info.st_blocks * 512
                        inodes += 1
                        if stat.S_ISREG(info.st_mode):
                            logical += info.st_size
                    if stat.S_ISDIR(info.st_mode):
                        if key in seen:
                            raise ValueError("Repeated storage directory")
                        child = os.open(entry.name, DIR_FLAGS, dir_fd=fd)
                        try:
                            actual = os.fstat(child)
                            if (actual.st_dev, actual.st_ino) != key:
                                raise ValueError("Storage directory changed during scan")
                            seen.add(key)
                            visit(child, depth + 1)
                        finally:
                            os.close(child)
                    elif deduplicate:
                        seen.add(key)
        visit(root_fd, 0)
        return allocated, logical, inodes
    finally:
        os.close(root_fd)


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
                    "filesystem_quota_option_present": False,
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
                "filesystem_quota_option_present": detect_fs_quota_support(home),
                "kernel_quota_enforced": verify_kernel_user_quota(home, args.account_id, disk_mb, inode_quota),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
