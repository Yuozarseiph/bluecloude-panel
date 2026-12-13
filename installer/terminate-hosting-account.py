#!/usr/bin/env python3
"""Remove all Linux OS, PHP-FPM, Nginx, slice, home, and backup artifacts for
a disabled hosting account whose database domains and DBs are already removed.
"""
import argparse
import contextlib
import fcntl
import grp
import json
import os
import pathlib
import pwd
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
DATABASE = pathlib.Path("/var/lib/hosting-panel/panel.sqlite3")
LOCK = pathlib.Path("/run/lock/bluecloude-preview-sites.lock")
DOCS = pathlib.Path("/var/lib/bluecloude-preview-sites")
MOUNT_BASE = DOCS / ".account-homes"
HOMES = pathlib.Path("/home")
REGISTRY = pathlib.Path("/var/lib/hosting-panel-homes")
PHP_CONF_BASE = pathlib.Path("/etc/bluecloude-php-accounts")
SYSTEMD_DIR = pathlib.Path("/etc/systemd/system")
BACKUP_BASE = pathlib.Path("/var/lib/bluecloude-backups")
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
MAX_REMOVE_DEPTH = 64


def die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    raise SystemExit(1)


def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    if check and res.returncode != 0:
        die(f"Command failed ({' '.join(cmd)}): {res.stderr.strip() or res.stdout.strip()}")
    return res


def checked_dir(path: pathlib.Path, mode: int | None = None) -> os.stat_result:
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError(f"Unsafe managed directory: {path}")
    if mode is not None and stat.S_IMODE(info.st_mode) != mode:
        raise ValueError(f"Unexpected directory mode on {path}")
    return info


def checked_file(path: pathlib.Path, mode: int | None = None) -> os.stat_result:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
        raise ValueError(f"Unsafe managed file: {path}")
    if mode is not None and stat.S_IMODE(info.st_mode) != mode:
        raise ValueError(f"Unexpected file mode on {path}")
    return info


@contextlib.contextmanager
def hosting_lock():
    fd = os.open(LOCK, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
            raise ValueError("Unsafe hosting lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if os.path.lexists(DOCS / ".root-batch-pending"):
            raise ValueError("Document root recovery pending")
        yield
    finally:
        os.close(fd)


def verify_termination_db_state(account_id: int, db_path: pathlib.Path = DATABASE) -> None:
    info = db_path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("Unsafe hosting database")
    with sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        row = db.execute("SELECT role, enabled FROM users WHERE id=?", (account_id,)).fetchone()
        if not row or row[0] != "user" or row[1] != 0:
            raise ValueError("Disabled user account required before termination")
        for tbl in ("hosting_managed_domains", "hosting_site_owners", "hosting_databases"):
            cnt = db.execute(f"SELECT count(*) FROM {tbl} WHERE user_id=?", (account_id,)).fetchone()[0]
            if cnt != 0:
                raise ValueError(f"Remaining {tbl} rows prevent OS termination")


def remove_root_tree(path: pathlib.Path) -> None:
    if not os.path.lexists(path):
        return
    checked_dir(path)
    for child in list(path.iterdir()):
        if child.is_dir() and not child.is_symlink():
            remove_root_tree(child)
        else:
            checked_file(child)
            child.unlink()
    path.rmdir()


def kill_uid_processes(uid: int) -> None:
    if uid < 1000:
        raise ValueError("Refusing to terminate system UID processes")
    deadline = time.monotonic() + 3.0
    while True:
        pids: list[int] = []
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            pid = int(entry)
            if pid == os.getpid():
                continue
            try:
                status = pathlib.Path(f"/proc/{pid}/status").read_text(encoding="ascii", errors="replace")
            except OSError:
                continue
            for line in status.splitlines():
                if line.startswith("Uid:"):
                    if any(part.isdigit() and int(part) == uid for part in line.split()[1:5]):
                        pids.append(pid)
                    break
        if not pids:
            return
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Processes still active for UID {uid}")
        time.sleep(0.1)


def clear_quota_if_active(acct: str) -> None:
    setquota = shutil.which("setquota") or ("/usr/sbin/setquota" if pathlib.Path("/usr/sbin/setquota").is_file() else "")
    quotaon = shutil.which("quotaon") or ("/usr/sbin/quotaon" if pathlib.Path("/usr/sbin/quotaon").is_file() else "")
    if not setquota or not quotaon:
        return
    res = subprocess.run(["findmnt", "-no", "TARGET,OPTIONS", "-T", str(HOMES)], check=False, capture_output=True, text=True)
    if res.returncode != 0 or not res.stdout.strip():
        return
    parts = res.stdout.strip().split(None, 1)
    target = parts[0]
    opts = {o.split("=")[0].strip() for o in (parts[1] if len(parts) > 1 else "").split(",") if o.strip()}
    if not (opts & {"usrquota", "usrjquota", "quota"}):
        return
    qcheck = subprocess.run([quotaon, "-pu", target], check=False, capture_output=True, text=True)
    if qcheck.returncode == 0 or "is on" in (qcheck.stdout + qcheck.stderr):
        subprocess.run([setquota, "-u", acct, "0", "0", "0", "0", target], check=False, capture_output=True, text=True)


def clear_dir_fd(dir_fd: int, expected_dev: int, depth: int = 0) -> None:
    """Safely remove contents of a tenant home using pinned directory descriptors."""
    if depth > MAX_REMOVE_DEPTH:
        raise ValueError("Home directory nesting limit exceeded during cleanup")
    for entry in list(os.scandir(dir_fd)):
        info = os.stat(entry.name, dir_fd=dir_fd, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            if info.st_dev != expected_dev:
                raise ValueError("Refusing to cross mount boundary inside account home")
            child_fd = os.open(entry.name, DIR_FLAGS, dir_fd=dir_fd)
            try:
                actual = os.fstat(child_fd)
                if (actual.st_dev, actual.st_ino) != (info.st_dev, info.st_ino):
                    raise ValueError("Directory replaced during cleanup")
                clear_dir_fd(child_fd, expected_dev, depth + 1)
            finally:
                os.close(child_fd)
            os.rmdir(entry.name, dir_fd=dir_fd)
        else:
            os.unlink(entry.name, dir_fd=dir_fd)


def remove_home_safe(home: pathlib.Path) -> None:
    if not os.path.lexists(home):
        return
    home_base_dev = checked_dir(HOMES).st_dev
    fd = os.open(home, DIR_FLAGS)
    try:
        info = os.fstat(fd)
        if info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o750 or info.st_dev != home_base_dev:
            raise ValueError(f"Unsafe home boundary: {home}")
        clear_dir_fd(fd, info.st_dev, 0)
    finally:
        os.close(fd)
    home.rmdir()


def remove_backup_dir(bdir: pathlib.Path) -> None:
    if not os.path.lexists(bdir):
        return
    checked_dir(BACKUP_BASE, 0o700)
    checked_dir(bdir, 0o700)
    for child in list(bdir.iterdir()):
        info = child.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_gid != 0 or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError(f"Unsafe backup object in {bdir}")
        child.unlink()
    bdir.rmdir()


def terminate_account(account_id: int) -> dict:
    if not 1 <= account_id <= 999999999:
        raise ValueError("Invalid account ID")
    acct = f"bcacct-{account_id}"
    with hosting_lock():
        verify_termination_db_state(account_id)

        svc = f"bluecloude-php-account@{acct}.service"
        subprocess.run(["systemctl", "disable", "--now", svc], check=False, capture_output=True)
        for _ in range(25):
            if subprocess.run(["systemctl", "is-active", "--quiet", svc], check=False).returncode != 0:
                break
            time.sleep(0.2)

        unit_reloaded = False
        svc_drop = SYSTEMD_DIR / f"{svc}.d"
        if os.path.lexists(svc_drop):
            remove_root_tree(svc_drop)
            unit_reloaded = True
        want_link = SYSTEMD_DIR / "multi-user.target.wants" / svc
        if os.path.islink(want_link):
            want_link.unlink()
            unit_reloaded = True

        conf_dir = PHP_CONF_BASE / acct
        if os.path.lexists(conf_dir):
            checked_dir(PHP_CONF_BASE)
            remove_root_tree(conf_dir)

        nginx_drop = SYSTEMD_DIR / "bluecloude-preview-nginx.service.d" / f"60-home-{acct}.conf"
        nginx_changed = False
        if os.path.lexists(nginx_drop):
            checked_file(nginx_drop)
            nginx_drop.unlink()
            nginx_changed = True
            unit_reloaded = True

        if unit_reloaded:
            run(["systemctl", "daemon-reload"])
        if nginx_changed and subprocess.run(["systemctl", "is-active", "--quiet", "bluecloude-preview-nginx.service"], check=False).returncode == 0:
            run(["systemctl", "restart", "bluecloude-preview-nginx.service"])

        mount_dir = MOUNT_BASE / acct
        if os.path.lexists(mount_dir):
            checked_dir(MOUNT_BASE)
            checked_dir(mount_dir)
            if os.path.ismount(mount_dir):
                raise ValueError("Account home mount target still mounted")
            mount_dir.rmdir()

        run([sys.executable, "-I", str(HERE / "apply-account-limits.py"), str(account_id), "--remove"])

        home = HOMES / acct
        pw = None
        try:
            pw = pwd.getpwnam(acct)
        except KeyError:
            pass
        if pw is not None:
            if pw.pw_uid < 1000 or pw.pw_dir != str(home):
                raise ValueError("Linux identity outside managed hosting bounds")
            kill_uid_processes(pw.pw_uid)
            clear_quota_if_active(acct)

        remove_home_safe(home)

        if pw is not None:
            run(["/usr/sbin/userdel", acct])
            try:
                pwd.getpwnam(acct)
            except KeyError:
                pass
            else:
                raise RuntimeError("Linux user still exists after userdel")
        try:
            grp.getgrnam(acct)
        except KeyError:
            pass
        else:
            run(["/usr/sbin/groupdel", acct])
            try:
                grp.getgrnam(acct)
            except KeyError:
                pass
            else:
                raise RuntimeError("Linux group still exists after groupdel")

        reg = REGISTRY / f"{account_id}.json"
        if os.path.lexists(reg):
            checked_dir(REGISTRY, 0o700)
            checked_file(reg, 0o600)
            reg.unlink()

        remove_backup_dir(BACKUP_BASE / acct)

    return {"account_id": account_id, "terminated": True}


def main() -> int:
    if os.geteuid() != 0:
        die("Run as root.")
    parser = argparse.ArgumentParser(description="Cleanly terminate a hosting account's OS artifacts.")
    parser.add_argument("account_id", type=int)
    args = parser.parse_args()
    try:
        print(json.dumps(terminate_account(args.account_id)))
        return 0
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        die(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
