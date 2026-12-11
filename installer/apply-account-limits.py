#!/usr/bin/env python3
"""Apply and verify a real systemd cgroup v2 slice for a hosting account."""
import argparse
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile

DEFAULT_DB = pathlib.Path("/var/lib/hosting-panel/panel.sqlite3")
SYSTEMD_DIR = pathlib.Path("/etc/systemd/system")
CGROUP_ROOT = pathlib.Path("/sys/fs/cgroup")


def die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    raise SystemExit(1)


def read_account_limits(db_path: pathlib.Path, account_id: int) -> tuple[int, int, int]:
    if not db_path.is_file() or db_path.is_symlink():
        die(f"Invalid SQLite database path: {db_path}")
    uri = db_path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        row = conn.execute(
            "SELECT u.enabled, h.cpu_quota_percent, h.memory_max_mb, h.tasks_max "
            "FROM hosting_accounts h JOIN users u ON u.id = h.user_id "
            "WHERE h.user_id = ?",
            (account_id,),
        ).fetchone()
    if row is None:
        die(f"Hosting account {account_id} not found.")
    enabled, cpu, mem_mb, tasks = row
    if not enabled:
        die(f"Hosting account {account_id} is disabled.")
    if not (10 <= cpu <= 800 and 32 <= mem_mb <= 65536 and 8 <= tasks <= 4096):
        die(f"Account {account_id} limits out of bounds: cpu={cpu} mem={mem_mb} tasks={tasks}")
    return int(cpu), int(mem_mb), int(tasks)


def slice_name(account_id: int) -> str:
    return f"bluecloude-acct-{account_id}.slice"


def run(cmd: list[str]) -> None:
    res = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if res.returncode != 0:
        die(f"Command failed ({' '.join(cmd)}): {res.stderr.strip() or res.stdout.strip()}")


def verify_slice_config(unit: str, cpu: int, mem_mb: int, tasks: int) -> dict:
    res = subprocess.run(
        [
            "systemctl",
            "show",
            "-p",
            "ControlGroup",
            "-p",
            "CPUQuotaPerSecUSec",
            "-p",
            "MemoryMax",
            "-p",
            "TasksMax",
            unit,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        die(f"systemctl show failed: {res.stderr.strip()}")
    props = {}
    for line in res.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            props[k] = v.strip()

    expected_mem = mem_mb * 1024 * 1024
    if props.get("MemoryMax") != str(expected_mem):
        die(f"Slice MemoryMax mismatch: got {props.get('MemoryMax')!r}, expected {expected_mem}")
    if props.get("TasksMax") != str(tasks):
        die(f"Slice TasksMax mismatch: got {props.get('TasksMax')!r}, expected {tasks}")

    cg_rel = props.get("ControlGroup", "").lstrip("/")
    cg = CGROUP_ROOT / cg_rel if cg_rel else None
    if cg and cg.is_dir():
        cpu_raw = (cg / "cpu.max").read_text(encoding="utf-8").strip().split()
        if len(cpu_raw) != 2 or cpu_raw[0] == "max":
            die(f"Unexpected cpu.max: {cpu_raw!r}")
        actual_cpu = round(100.0 * int(cpu_raw[0]) / int(cpu_raw[1]))
        if actual_cpu != cpu:
            die(f"Kernel cpu.max mismatch: got {actual_cpu}%, expected {cpu}%")
        mem_raw = (cg / "memory.max").read_text(encoding="utf-8").strip()
        if mem_raw == "max" or int(mem_raw) != expected_mem:
            die(f"Kernel memory.max mismatch: got {mem_raw!r}, expected {expected_mem}")
        pids_raw = (cg / "pids.max").read_text(encoding="utf-8").strip()
        if pids_raw == "max" or int(pids_raw) != tasks:
            die(f"Kernel pids.max mismatch: got {pids_raw!r}, expected {tasks}")

    return {
        "slice": unit,
        "cgroup": str(cg) if cg else "",
        "cpu_quota_percent": cpu,
        "memory_max_bytes": expected_mem,
        "tasks_max": tasks,
    }


def main() -> int:
    if os.geteuid() != 0:
        die("Run as root.")
    parser = argparse.ArgumentParser(description="Apply or remove account cgroup v2 slice limits.")
    parser.add_argument("account_id", type=int)
    parser.add_argument("--db", type=pathlib.Path, default=DEFAULT_DB)
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args()
    if args.account_id < 1 or args.account_id > 999999999:
        die("Account ID must be a positive integer.")

    unit = slice_name(args.account_id)
    unit_path = SYSTEMD_DIR / unit

    if args.remove:
        subprocess.run(["systemctl", "stop", unit], check=False, capture_output=True)
        if unit_path.exists() and not unit_path.is_symlink():
            unit_path.unlink()
        run(["systemctl", "daemon-reload"])
        print(json.dumps({"slice": unit, "removed": True}))
        return 0

    cpu, mem_mb, tasks = read_account_limits(args.db, args.account_id)
    content = (
        "[Unit]\n"
        f"Description=BlueCloude hosting account resource slice (bcacct-{args.account_id})\n"
        "Before=slices.target\n\n"
        "[Slice]\n"
        "CPUAccounting=yes\n"
        f"CPUQuota={cpu}%\n"
        "MemoryAccounting=yes\n"
        f"MemoryMax={mem_mb}M\n"
        "TasksAccounting=yes\n"
        f"TasksMax={tasks}\n"
        "IOAccounting=yes\n"
    )
    fd, tmp_name = tempfile.mkstemp(prefix=f".{unit}.", dir=str(SYSTEMD_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, unit_path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)

    run(["systemctl", "daemon-reload"])
    run(["systemctl", "start", unit])
    verified = verify_slice_config(unit, cpu, mem_mb, tasks)
    print(json.dumps(verified))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
