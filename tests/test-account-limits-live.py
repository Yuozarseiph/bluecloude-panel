#!/usr/bin/env python3
"""Live Ubuntu VM acceptance test for account-level cgroup v2 slice enforcement."""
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
APPLY = ROOT / "installer" / "apply-account-limits.py"
DISPOSABLE_ID = 999901


def run_json(cmd: list[str]) -> dict:
    res = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if res.returncode != 0:
        raise AssertionError(f"Command failed ({cmd}): {res.stderr}\n{res.stdout}")
    return json.loads(res.stdout)


def make_fixture_db(path: pathlib.Path, cpu: int, mem_mb: int, tasks: int, io_mbps: int = 0, io_iops: int = 0) -> None:
    with sqlite3.connect(path) as db:
        db.executescript(
            """
            CREATE TABLE users (id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL);
            CREATE TABLE hosting_accounts (
                user_id INTEGER PRIMARY KEY,
                cpu_quota_percent INTEGER NOT NULL,
                memory_max_mb INTEGER NOT NULL,
                tasks_max INTEGER NOT NULL,
                disk_quota_mb INTEGER NOT NULL DEFAULT 1024,
                inode_quota INTEGER NOT NULL DEFAULT 25000,
                io_bandwidth_mbps INTEGER NOT NULL DEFAULT 0,
                io_iops_max INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        db.execute("INSERT INTO users(id, enabled) VALUES (?, 1)", (DISPOSABLE_ID,))
        db.execute(
            "INSERT INTO hosting_accounts(user_id, cpu_quota_percent, memory_max_mb, tasks_max, io_bandwidth_mbps, io_iops_max) VALUES (?, ?, ?, ?, ?, ?)",
            (DISPOSABLE_ID, cpu, mem_mb, tasks, io_mbps, io_iops),
        )


def main() -> int:
    if os.geteuid() != 0:
        print("Run as root on the Ubuntu VM.", file=sys.stderr)
        return 1
    global DISPOSABLE_ID
    DISPOSABLE_ID, = _fixture.allocate("limits")

    controllers = pathlib.Path("/sys/fs/cgroup/cgroup.controllers").read_text(encoding="utf-8").split()
    for required in ("cpu", "memory", "pids"):
        assert required in controllers, f"Missing cgroup v2 controller: {required}"

    with tempfile.TemporaryDirectory(prefix="bc-limits-live-") as tmp:
        db_path = pathlib.Path(tmp) / "fixture.sqlite3"
        make_fixture_db(db_path, cpu=75, mem_mb=192, tasks=48, io_mbps=25, io_iops=250)
        try:
            out1 = run_json([sys.executable, "-I", str(APPLY), str(DISPOSABLE_ID), "--db", str(db_path)])
            assert out1["cpu_quota_percent"] == 75
            assert out1["memory_max_bytes"] == 192 * 1024 * 1024
            assert out1["tasks_max"] == 48
            assert out1["io_bandwidth_bytes"] == 25 * 1048576
            assert out1["io_iops_max"] == 250

            # Execute a real process inside the account slice and verify the
            # actual kernel cgroup v2 limits governing that process's slice.
            probe_code = (
                "import json, pathlib; "
                "rel = pathlib.Path('/proc/self/cgroup').read_text().strip().split(':', 2)[2].lstrip('/'); "
                "cg = pathlib.Path('/sys/fs/cgroup') / rel; "
                "sl = cg.parent; "
                "io_raw = (sl / 'io.max').read_text().strip() if (sl / 'io.max').is_file() else ''; "
                "print(json.dumps({"
                "'cgroup': rel, "
                "'cpu_max': (sl / 'cpu.max').read_text().strip(), "
                "'memory_max': (sl / 'memory.max').read_text().strip(), "
                "'pids_max': (sl / 'pids.max').read_text().strip(), "
                "'io_max': io_raw"
                "}))"
            )
            probe = run_json(
                [
                    "systemd-run",
                    "--wait",
                    "--pipe",
                    "--quiet",
                    f"--slice={out1['slice']}",
                    sys.executable,
                    "-I",
                    "-c",
                    probe_code,
                ]
            )
            assert out1["slice"] in probe["cgroup"], f"Process not placed in slice: {probe!r}"
            q, p = probe["cpu_max"].split()
            assert round(100.0 * int(q) / int(p)) == 75, probe
            assert int(probe["memory_max"]) == 192 * 1024 * 1024, probe
            assert int(probe["pids_max"]) == 48, probe
            assert f"rbps={25 * 1048576}" in probe["io_max"] and "riops=250" in probe["io_max"], probe

            # Update limits in fixture DB (including clearing I/O caps to 0 = max) and verify live kernel propagation.
            with sqlite3.connect(db_path) as db:
                db.execute(
                    "UPDATE hosting_accounts SET cpu_quota_percent=120, memory_max_mb=256, tasks_max=64, io_bandwidth_mbps=0, io_iops_max=0 WHERE user_id=?",
                    (DISPOSABLE_ID,),
                )
            out2 = run_json([sys.executable, "-I", str(APPLY), str(DISPOSABLE_ID), "--db", str(db_path)])
            assert out2["io_bandwidth_bytes"] is None and out2["io_iops_max"] is None, out2
            probe2 = run_json(
                [
                    "systemd-run",
                    "--wait",
                    "--pipe",
                    "--quiet",
                    f"--slice={out2['slice']}",
                    sys.executable,
                    "-I",
                    "-c",
                    probe_code,
                ]
            )
            q2, p2 = probe2["cpu_max"].split()
            assert round(100.0 * int(q2) / int(p2)) == 120, probe2
            assert int(probe2["memory_max"]) == 256 * 1024 * 1024, probe2
            assert int(probe2["pids_max"]) == 64, probe2
            assert all(tok in probe2["io_max"] or probe2["io_max"] == "" for tok in ("rbps=max", "wbps=max", "riops=max", "wiops=max")), probe2
            print(f"PASS: account cgroup v2 slice kernel enforcement verified and updated ({out2['slice']}).")
        finally:
            run_json([sys.executable, "-I", str(APPLY), str(DISPOSABLE_ID), "--remove"])
            assert not (pathlib.Path("/etc/systemd/system") / f"bluecloude-acct-{DISPOSABLE_ID}.slice").exists()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
