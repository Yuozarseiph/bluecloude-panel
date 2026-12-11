#!/usr/bin/env python3
"""Live Ubuntu VM acceptance test for account-level cgroup v2 slice enforcement."""
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
APPLY = ROOT / "installer" / "apply-account-limits.py"
DISPOSABLE_ID = 999901


def run_json(cmd: list[str]) -> dict:
    res = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if res.returncode != 0:
        raise AssertionError(f"Command failed ({cmd}): {res.stderr}\n{res.stdout}")
    return json.loads(res.stdout)


def make_fixture_db(path: pathlib.Path, cpu: int, mem_mb: int, tasks: int) -> None:
    with sqlite3.connect(path) as db:
        db.executescript(
            """
            CREATE TABLE users (id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL);
            CREATE TABLE hosting_accounts (
                user_id INTEGER PRIMARY KEY,
                cpu_quota_percent INTEGER NOT NULL,
                memory_max_mb INTEGER NOT NULL,
                tasks_max INTEGER NOT NULL
            );
            """
        )
        db.execute("INSERT INTO users(id, enabled) VALUES (?, 1)", (DISPOSABLE_ID,))
        db.execute(
            "INSERT INTO hosting_accounts(user_id, cpu_quota_percent, memory_max_mb, tasks_max) VALUES (?, ?, ?, ?)",
            (DISPOSABLE_ID, cpu, mem_mb, tasks),
        )


def main() -> int:
    if os.geteuid() != 0:
        print("Run as root on the Ubuntu VM.", file=sys.stderr)
        return 1
    controllers = pathlib.Path("/sys/fs/cgroup/cgroup.controllers").read_text(encoding="utf-8").split()
    for required in ("cpu", "memory", "pids"):
        assert required in controllers, f"Missing cgroup v2 controller: {required}"

    with tempfile.TemporaryDirectory(prefix="bc-limits-live-") as tmp:
        db_path = pathlib.Path(tmp) / "fixture.sqlite3"
        make_fixture_db(db_path, cpu=75, mem_mb=192, tasks=48)
        try:
            out1 = run_json([sys.executable, "-I", str(APPLY), str(DISPOSABLE_ID), "--db", str(db_path)])
            assert out1["cpu_quota_percent"] == 75
            assert out1["memory_max_bytes"] == 192 * 1024 * 1024
            assert out1["tasks_max"] == 48

            # Execute a real process inside the account slice and verify its /proc/self/cgroup.
            probe = subprocess.run(
                [
                    "systemd-run",
                    "--wait",
                    "--pipe",
                    "--quiet",
                    f"--slice={out1['slice']}",
                    "/bin/cat",
                    "/proc/self/cgroup",
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            assert probe.returncode == 0, f"systemd-run probe failed: {probe.stderr}"
            assert out1["slice"] in probe.stdout, f"Process not placed in slice: {probe.stdout!r}"

            # Update limits in fixture DB and verify live kernel propagation.
            with sqlite3.connect(db_path) as db:
                db.execute(
                    "UPDATE hosting_accounts SET cpu_quota_percent=120, memory_max_mb=256, tasks_max=64 WHERE user_id=?",
                    (DISPOSABLE_ID,),
                )
            out2 = run_json([sys.executable, "-I", str(APPLY), str(DISPOSABLE_ID), "--db", str(db_path)])
            assert out2["cpu_quota_percent"] == 120
            assert out2["memory_max_bytes"] == 256 * 1024 * 1024
            assert out2["tasks_max"] == 64
            print(f"PASS: account cgroup v2 slice verified and updated ({out2['slice']}).")
        finally:
            run_json([sys.executable, "-I", str(APPLY), str(DISPOSABLE_ID), "--remove"])
            assert not (pathlib.Path("/etc/systemd/system") / f"bluecloude-acct-{DISPOSABLE_ID}.slice").exists()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
