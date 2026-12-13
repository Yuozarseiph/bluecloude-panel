#!/usr/bin/env python3
"""Apply and verify a real systemd cgroup v2 slice for a hosting account."""
import argparse
import hashlib
import importlib.util
import json
import os
import pathlib
import pwd
import shutil
import sqlite3
import subprocess
import sys
import tempfile

DEFAULT_DB = pathlib.Path("/var/lib/hosting-panel/panel.sqlite3")
PHP_REGISTRY = pathlib.Path("/etc/hosting-panel/preview-php-enabled")
SYSTEMD_DIR = pathlib.Path("/etc/systemd/system")
CGROUP_ROOT = pathlib.Path("/sys/fs/cgroup")
HOMES_ROOT = pathlib.Path("/home")
SUPPORTS_IO_LIMITS = True


def die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    raise SystemExit(1)


def read_account_limits(db_path: pathlib.Path, account_id: int, native_resume: bool = False) -> tuple[int, int, int]:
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
        resume = native_resume and conn.execute("SELECT 1 FROM hosting_account_lifecycle l JOIN hosting_account_resume_domains r ON r.user_id=l.user_id JOIN hosting_managed_domains m ON m.domain=r.domain AND m.user_id=r.user_id WHERE l.user_id=? AND l.phase='resuming' AND m.state='pending' AND m.suspended=0 AND m.operation='apply'", (account_id,)).fetchone() is not None
    if row is None:
        die(f"Hosting account {account_id} not found.")
    enabled, cpu, mem_mb, tasks = row
    if not enabled and not resume:
        die(f"Hosting account {account_id} is disabled.")
    if not (10 <= cpu <= 800 and 32 <= mem_mb <= 65536 and 8 <= tasks <= 4096):
        die(f"Account {account_id} limits out of bounds: cpu={cpu} mem={mem_mb} tasks={tasks}")
    return int(cpu), int(mem_mb), int(tasks)


def read_account_extra_limits(db_path: pathlib.Path, account_id: int) -> tuple[int, int, int, int]:
    if not db_path.is_file() or db_path.is_symlink():
        die(f"Invalid SQLite database path: {db_path}")
    uri = db_path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(hosting_accounts)").fetchall()}
        io_bw_col = "io_bandwidth_mbps" if "io_bandwidth_mbps" in cols else "0"
        io_iops_col = "io_iops_max" if "io_iops_max" in cols else "0"
        disk_col = "disk_quota_mb" if "disk_quota_mb" in cols else "1024"
        inode_col = "inode_quota" if "inode_quota" in cols else "25000"
        row = conn.execute(
            f"SELECT {io_bw_col}, {io_iops_col}, {disk_col}, {inode_col} FROM hosting_accounts WHERE user_id = ?",
            (account_id,),
        ).fetchone()
    if row is None:
        die(f"Hosting account {account_id} not found.")
    io_mbps, io_iops, disk_mb, inode_quota = (int(v) for v in row)
    if not (0 <= io_mbps <= 10240 and (io_iops == 0 or 10 <= io_iops <= 1000000)):
        die(f"Account {account_id} I/O limits out of bounds: io_mbps={io_mbps} io_iops={io_iops}")
    return io_mbps, io_iops, disk_mb, inode_quota


def _home_quota_mount(path: pathlib.Path = HOMES_ROOT) -> tuple[str, bool]:
    res = subprocess.run(["findmnt", "-no", "TARGET,OPTIONS", "-T", str(path)], check=False, capture_output=True, text=True, timeout=5)
    if res.returncode != 0 or not res.stdout.strip():
        return "", False
    parts = res.stdout.strip().split(None, 1)
    target = parts[0]
    opts = {o.split("=")[0].strip() for o in (parts[1] if len(parts) > 1 else "").split(",") if o.strip()}
    if not (opts & {"usrquota", "usrjquota", "quota"}):
        return target, False
    quotaon = shutil.which("quotaon") or ("/usr/sbin/quotaon" if pathlib.Path("/usr/sbin/quotaon").is_file() else "")
    if not quotaon:
        return target, False
    qcheck = subprocess.run([quotaon, "-pu", target], check=False, capture_output=True, text=True, timeout=5, env={**os.environ, "LC_ALL": "C"})
    return target, ("is on" in qcheck.stdout and "is off" not in qcheck.stdout)


def apply_filesystem_quota(account_id: int, disk_mb: int, inode_quota: int) -> bool:
    acct = f"bcacct-{account_id}"
    home = HOMES_ROOT / acct
    if not home.is_dir() or home.is_symlink():
        return False
    try:
        pw = pwd.getpwnam(acct)
    except KeyError:
        return False
    if not (64 <= disk_mb <= 1048576 and 500 <= inode_quota <= 10000000) or pw.pw_uid < 1000 or pw.pw_dir != str(home) or pw.pw_gecos != f"BlueCloude managed account {account_id}" or home.stat().st_uid != 0 or home.stat().st_gid != pw.pw_gid:
        return False
    target, active = _home_quota_mount(home)
    if not active or not target:
        return False
    setquota = shutil.which("setquota") or ("/usr/sbin/setquota" if pathlib.Path("/usr/sbin/setquota").is_file() else "")
    if not setquota:
        return False
    kb = str(disk_mb * 1024)
    inodes = str(inode_quota)
    res = subprocess.run([setquota, "-u", acct, kb, kb, inodes, inodes, target], check=False, capture_output=True, text=True, timeout=15)
    if res.returncode != 0:
        return False
    return verify_filesystem_quota(home, account_id, disk_mb, inode_quota)


def verify_filesystem_quota(home, account_id, disk_mb, inode_quota):
    spec = importlib.util.spec_from_file_location("storage_quota_readback", pathlib.Path(__file__).with_name("check-account-storage.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.verify_kernel_user_quota(home, account_id, disk_mb, inode_quota)


def filesystem_quota_state(db_path, account_id):
    """Report unverified filesystems without treating unsupported mounts as drift."""
    home = HOMES_ROOT / f"bcacct-{account_id}"
    if not home.is_dir() or home.is_symlink():
        return "unavailable"
    try:
        _, active = _home_quota_mount(home)
        if not active:
            return "unavailable"
        _, _, disk_mb, inodes = read_account_extra_limits(db_path, account_id)
        return "verified" if verify_filesystem_quota(home, account_id, disk_mb, inodes) else "drift"
    except (OSError, ValueError, subprocess.SubprocessError, SystemExit):
        return "unavailable"


def reset_kernel_io_max_if_unlimited(unit: str, io_mbps: int, io_iops: int) -> None:
    if io_mbps > 0 and io_iops > 0:
        return
    io_max = CGROUP_ROOT / "bluecloude.slice" / "bluecloude-acct.slice" / unit / "io.max"
    if not io_max.is_file() or io_max.is_symlink():
        return
    for line in io_max.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if not fields or ":" not in fields[0]:
            continue
        dev = fields[0]
        vals = dict(item.split("=", 1) for item in fields[1:] if "=" in item)
        need_bps = io_mbps == 0 and (vals.get("rbps") != "max" or vals.get("wbps") != "max")
        need_iops = io_iops == 0 and (vals.get("riops") != "max" or vals.get("wiops") != "max")
        if not need_bps and not need_iops:
            continue
        want_rbps = "max" if io_mbps == 0 else vals.get("rbps", "max")
        want_wbps = "max" if io_mbps == 0 else vals.get("wbps", "max")
        want_riops = "max" if io_iops == 0 else vals.get("riops", "max")
        want_wiops = "max" if io_iops == 0 else vals.get("wiops", "max")
        io_max.write_text(
            f"{dev} rbps={want_rbps} wbps={want_wbps} riops={want_riops} wiops={want_wiops}\n",
            encoding="utf-8",
        )


def parse_io_max(raw: str) -> list[dict[str, str]]:
    rows = []
    for line in raw.splitlines():
        fields = line.split()
        if not fields:
            continue
        maj_min = fields[0].split(":")
        if len(maj_min) != 2 or not all(p.isdigit() for p in maj_min):
            raise ValueError(f"Malformed io.max device: {fields[0]!r}")
        vals: dict[str, str] = {}
        for item in fields[1:]:
            if "=" not in item:
                raise ValueError(f"Malformed io.max token: {item!r}")
            k, v = item.split("=", 1)
            vals[k] = v
        for key in ("rbps", "wbps", "riops", "wiops"):
            if key not in vals or (vals[key] != "max" and not vals[key].isdigit()):
                raise ValueError(f"Malformed io.max {key}: {vals.get(key)!r}")
        rows.append(vals)
    return rows


def slice_name(account_id: int) -> str:
    return f"bluecloude-acct-{account_id}.slice"


def php_unit_for_domain(domain: str) -> str:
    digest = hashlib.sha256(domain.encode("utf-8")).hexdigest()[:20]
    return f"bluecloude-php-preview@bcphp-{digest}.service"


def read_owned_php_units(db_path: pathlib.Path, account_id: int) -> list[str]:
    if not PHP_REGISTRY.is_dir():
        return []
    uri = db_path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        has_owners = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='hosting_site_owners'"
        ).fetchone()
        if not has_owners:
            return []
        rows = conn.execute(
            "SELECT domain FROM hosting_site_owners WHERE user_id = ? ORDER BY domain",
            (account_id,),
        ).fetchall()
    units = []
    for (domain,) in rows:
        marker = PHP_REGISTRY / domain
        if marker.is_file() and not marker.is_symlink():
            units.append(php_unit_for_domain(domain))
    return units


def attach_php_units(unit: str, php_units: list[str]) -> list[str]:
    attached = []
    dropin_text = f"[Service]\nSlice={unit}\n"
    changed = []
    for svc in php_units:
        dropin_dir = SYSTEMD_DIR / f"{svc}.d"
        dropin_dir.mkdir(mode=0o755, exist_ok=True)
        dropin = dropin_dir / "10-account-slice.conf"
        if not dropin.is_file() or dropin.read_text(encoding="utf-8") != dropin_text:
            dropin.write_text(dropin_text, encoding="utf-8")
            os.chmod(dropin, 0o644)
            changed.append(svc)
        attached.append(svc)
    if changed:
        run(["systemctl", "daemon-reload"])
        for svc in changed:
            if subprocess.run(["systemctl", "is-active", "--quiet", svc], check=False).returncode == 0:
                run(["systemctl", "restart", svc])
    return attached


def detach_php_units(unit: str) -> None:
    needle = f"Slice={unit}"
    restarted = []
    for dropin in SYSTEMD_DIR.glob("bluecloude-php-preview@bcphp-*.service.d/10-account-slice.conf"):
        if dropin.is_file() and not dropin.is_symlink() and needle in dropin.read_text(encoding="utf-8"):
            svc = dropin.parent.name[:-2]
            dropin.unlink()
            try:
                dropin.parent.rmdir()
            except OSError:
                pass
            restarted.append(svc)
    if restarted:
        run(["systemctl", "daemon-reload"])
        for svc in restarted:
            if subprocess.run(["systemctl", "is-active", "--quiet", svc], check=False).returncode == 0:
                run(["systemctl", "restart", svc])


def run(cmd: list[str]) -> None:
    res = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if res.returncode != 0:
        die(f"Command failed ({' '.join(cmd)}): {res.stderr.strip() or res.stdout.strip()}")


def verify_slice_config(unit: str, cpu: int, mem_mb: int, tasks: int, io_mbps: int = 0, io_iops: int = 0) -> dict:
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

    # A configured unit is not proof of enforcement. The expected hierarchy
    # must exist and all controllers must report the requested caps.
    expected_group = f"/bluecloude.slice/bluecloude-acct.slice/{unit}"
    if props.get("ControlGroup") != expected_group:
        die("Account slice ControlGroup missing or unexpected")
    cg = CGROUP_ROOT / expected_group.lstrip("/")
    if not cg.is_dir() or cg.is_symlink():
        die("Account kernel cgroup unavailable")
    expected_io_bps = io_mbps * 1048576
    try:
        cpu_raw = (cg / "cpu.max").read_text(encoding="utf-8").split()
        if len(cpu_raw) != 2 or cpu_raw[0] == "max":
            die(f"Unexpected cpu.max: {cpu_raw!r}")
        quota, period = map(int, cpu_raw)
        if quota <= 0 or period <= 0 or abs(100 * quota / period - cpu) > 0.01:
            die("Kernel cpu.max mismatch")
        mem_raw = (cg / "memory.max").read_text(encoding="utf-8").strip()
        if mem_raw == "max" or int(mem_raw) != expected_mem:
            die("Kernel memory.max mismatch")
        pids_raw = (cg / "pids.max").read_text(encoding="utf-8").strip()
        if pids_raw == "max" or int(pids_raw) != tasks:
            die("Kernel pids.max mismatch")
        io_max_path = cg / "io.max"
        if io_mbps > 0 or io_iops > 0:
            if not io_max_path.is_file() or io_max_path.is_symlink():
                die("Kernel io.max unavailable")
            rows = parse_io_max(io_max_path.read_text(encoding="utf-8"))
            if not rows:
                die("Kernel io.max has no configured block device limits")
            expected = {"rbps": str(expected_io_bps) if io_mbps else "max",
                        "wbps": str(expected_io_bps) if io_mbps else "max",
                        "riops": str(io_iops) if io_iops else "max",
                        "wiops": str(io_iops) if io_iops else "max"}
            configured = [row for row in rows if any(v != "max" for v in row.values())]
            if not configured or any(row != expected for row in configured):
                die("Kernel io.max device limits mismatch")
        elif io_max_path.is_file() and not io_max_path.is_symlink():
            for row in parse_io_max(io_max_path.read_text(encoding="utf-8")):
                if any(row[k] != "max" for k in ("rbps", "wbps", "riops", "wiops")):
                    die("Kernel io.max expected unlimited")
    except (OSError, ValueError) as exc:
        die(f"Account kernel limit readback failed: {exc}")

    return {
        "slice": unit,
        "cgroup": str(cg) if cg else "",
        "cpu_quota_percent": cpu,
        "memory_max_bytes": expected_mem,
        "tasks_max": tasks,
        "io_bandwidth_bytes": expected_io_bps if io_mbps > 0 else None,
        "io_iops_max": io_iops if io_iops > 0 else None,
    }


def main() -> int:
    if os.geteuid() != 0:
        die("Run as root.")
    parser = argparse.ArgumentParser(description="Apply or remove account cgroup v2 slice limits.")
    parser.add_argument("account_id", type=int)
    parser.add_argument("--db", type=pathlib.Path, default=DEFAULT_DB)
    parser.add_argument("--remove", action="store_true")
    parser.add_argument("--native-resume", action="store_true")
    args = parser.parse_args()
    if args.account_id < 1 or args.account_id > 999999999:
        die("Account ID must be a positive integer.")

    unit = slice_name(args.account_id)
    unit_path = SYSTEMD_DIR / unit

    if args.remove and args.native_resume:
        die("Conflicting account limit operations.")
    if args.remove:
        detach_php_units(unit)
        subprocess.run(["systemctl", "stop", unit], check=False, capture_output=True)
        if unit_path.exists() and not unit_path.is_symlink():
            unit_path.unlink()
        run(["systemctl", "daemon-reload"])
        print(json.dumps({"slice": unit, "removed": True}))
        return 0

    cpu, mem_mb, tasks = read_account_limits(args.db, args.account_id, args.native_resume)
    io_mbps, io_iops, disk_mb, inode_quota = read_account_extra_limits(args.db, args.account_id)
    io_lines = ""
    if io_mbps > 0:
        io_bytes = io_mbps * 1048576
        io_lines += f"IOReadBandwidthMax=/home {io_bytes}\nIOWriteBandwidthMax=/home {io_bytes}\n"
    if io_iops > 0:
        io_lines += f"IOReadIOPSMax=/home {io_iops}\nIOWriteIOPSMax=/home {io_iops}\n"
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
        + io_lines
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
    reset_kernel_io_max_if_unlimited(unit, io_mbps, io_iops)
    attached = attach_php_units(unit, read_owned_php_units(args.db, args.account_id))
    verified = verify_slice_config(unit, cpu, mem_mb, tasks, io_mbps, io_iops)
    verified["attached_php_units"] = attached
    try:
        verified["kernel_quota_enforced"] = apply_filesystem_quota(args.account_id, disk_mb, inode_quota)
    except (OSError, subprocess.SubprocessError):
        verified["kernel_quota_enforced"] = False
    print(json.dumps(verified))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
