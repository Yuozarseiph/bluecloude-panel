#!/usr/bin/env python3
"""Automatically reconcile account cgroup v2 limits with SQLite desired state.

Runs from bluecloude-limits-reconcile.timer after boot and periodically. Only
active, enabled hosting accounts are considered; suspended or transitioning
accounts are left to the lifecycle worker. An account is re-applied only when
the kernel readback differs from the desired package/override values, and every
re-apply is verified by apply-account-limits.py itself.
"""
import contextlib
import fcntl
import importlib.util
import io
import json
import os
import pathlib
import sqlite3
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
LOCK = pathlib.Path("/run/lock/bluecloude-preview-sites.lock")
DEFAULT_DB = pathlib.Path("/var/lib/hosting-panel/panel.sqlite3")


def load_applier():
    spec = importlib.util.spec_from_file_location("apply_account_limits", HERE / "apply-account-limits.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def active_accounts(db_path: pathlib.Path) -> list[tuple[int, ...]]:
    uri = db_path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(hosting_accounts)").fetchall()}
        has_io = "io_bandwidth_mbps" in cols and "io_iops_max" in cols
        has_lifecycle = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='hosting_account_lifecycle'"
        ).fetchone()
        lifecycle = (
            " AND NOT EXISTS(SELECT 1 FROM hosting_account_lifecycle l WHERE l.user_id=h.user_id AND l.phase<>'active')"
            if has_lifecycle else ""
        )
        select_cols = "h.user_id, h.cpu_quota_percent, h.memory_max_mb, h.tasks_max"
        if has_io:
            select_cols += ", h.io_bandwidth_mbps, h.io_iops_max"
        return [tuple(map(int, r)) for r in conn.execute(
            f"SELECT {select_cols} "
            "FROM hosting_accounts h JOIN users u ON u.id=h.user_id WHERE u.enabled=1" + lifecycle +
            " ORDER BY h.user_id"
        ).fetchall()]


def in_sync(applier, account_id: int, *limits: int) -> bool:
    # verify_slice_config raises SystemExit (via die) on any mismatch or missing controller.
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            if len(limits) == 5 and getattr(applier, "SUPPORTS_IO_LIMITS", False):
                applier.verify_slice_config(applier.slice_name(account_id), *limits)
            else:
                applier.verify_slice_config(applier.slice_name(account_id), *limits[:3])
        return True
    except SystemExit:
        return False


@contextlib.contextmanager
def try_lock():
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def reconcile(db_path: pathlib.Path, applier, apply_cmd, lock_fn=None) -> dict:
    if lock_fn is None:
        lock_fn = contextlib.nullcontext
    report = {"checked": 0, "in_sync": [], "reapplied": [], "busy": [], "failed": [], "quota_unverified": []}
    def quota_state(account_id):
        check = getattr(applier, "filesystem_quota_state", None)
        return check(db_path, account_id) if check else "unavailable"

    for account_id, *limits in active_accounts(db_path):
        report["checked"] += 1
        quota = quota_state(account_id)
        if in_sync(applier, account_id, *limits) and quota != "drift":
            if quota != "verified":
                report["quota_unverified"].append(account_id)
            report["in_sync"].append(account_id)
            continue
        try:
            with lock_fn():
                current = {a[0]: a[1:] for a in active_accounts(db_path)}
                if account_id not in current:
                    continue
                quota = quota_state(account_id)
                if in_sync(applier, account_id, *current[account_id]) and quota != "drift":
                    if quota != "verified":
                        report["quota_unverified"].append(account_id)
                    report["in_sync"].append(account_id)
                    continue
                res = apply_cmd(account_id)
                after = quota_state(account_id)
        except BlockingIOError:
            report["busy"].append(account_id)
            continue
        if res.returncode == 0 and after == "drift":
            report["failed"].append({"account_id": account_id, "error": "Kernel user quota does not match desired limits"})
        elif res.returncode == 0:
            if after != "verified":
                report["quota_unverified"].append(account_id)
            report["reapplied"].append(account_id)
        else:
            report["failed"].append({"account_id": account_id, "error": (res.stderr or res.stdout).strip()[-300:]})
    return report


def main() -> int:
    if os.geteuid() != 0:
        print("ERROR: Run as root.", file=sys.stderr)
        return 1
    db_path = DEFAULT_DB
    if not db_path.is_file() or db_path.is_symlink():
        print("No panel database; nothing to reconcile.")
        return 0
    applier = load_applier()

    def apply_cmd(account_id: int):
        return subprocess.run(
            [sys.executable, "-I", str(HERE / "apply-account-limits.py"), str(account_id)],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60,
        )

    report = reconcile(db_path, applier, apply_cmd, lock_fn=try_lock)
    print(json.dumps(report))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
