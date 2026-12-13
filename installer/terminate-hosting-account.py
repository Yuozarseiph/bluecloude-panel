#!/usr/bin/env python3
"""Remove all Linux OS, PHP-FPM, Nginx, slice, home, and backup artifacts for
a disabled hosting account whose database domains and DBs are already removed.
"""
import argparse
import contextlib
import fcntl
import grp
import re
import importlib.util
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
    with contextlib.closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT u.role,u.enabled,l.phase,l.termination_pending FROM users u JOIN hosting_accounts h ON h.user_id=u.id JOIN hosting_account_lifecycle l ON l.user_id=u.id WHERE u.id=?", (account_id,)).fetchone()
        if row != ("user", 0, "suspended", 1):
            raise ValueError("Durable termination intent required before OS cleanup")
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


def verify_managed_identity(account_id: int):
    """Never delete a same-named external account or a changed UID/GID.

    A missing user after a partial userdel is allowed only with an intact
    matching reservation and no foreign principal using the reserved IDs.
    """
    acct = f"bcacct-{account_id}"
    home = HOMES / acct
    reg = REGISTRY / f"{account_id}.json"
    try:
        pw = pwd.getpwnam(acct)
    except KeyError:
        pw = None
    try:
        group = grp.getgrnam(acct)
    except KeyError:
        group = None
    if not os.path.lexists(reg):
        if pw is not None or group is not None or os.path.lexists(home):
            raise ValueError("Unmanaged identity/home; refusing termination")
        return None, None
    checked_dir(REGISTRY, 0o700)
    checked_file(reg, 0o600)
    state = json.loads(reg.read_text(encoding="ascii"))
    if state == {"user_id": account_id} and pw is None and group is None and not os.path.lexists(home):
        return None, None
    if not isinstance(state, dict) or set(state) != {"user_id", "uid", "gid"} or state["user_id"] != account_id:
        raise ValueError("Missing or invalid identity reservation")
    uid, gid = state["uid"], state["gid"]
    if type(uid) is not int or type(gid) is not int or uid < 1000 or gid < 1000:
        raise ValueError("Unsafe reserved UID/GID")
    if pw is not None and (pw.pw_uid, pw.pw_gid, pw.pw_dir, pw.pw_shell, pw.pw_gecos) != (uid, gid, str(home), "/usr/sbin/nologin", f"BlueCloude managed account {account_id}"):
        raise ValueError("Linux identity differs from reservation")
    if group is not None and (group.gr_gid != gid or any(member != acct for member in group.gr_mem)):
        raise ValueError("Linux group differs from reservation")
    if any(other.pw_name != acct and (other.pw_uid == uid or other.pw_gid == gid) for other in pwd.getpwall()):
        raise ValueError("Reserved UID/GID now belongs to another user")
    if any(other.gr_name != acct and other.gr_gid == gid for other in grp.getgrall()):
        raise ValueError("Reserved GID now belongs to another group")
    if os.path.lexists(home):
        if pw is None or group is None or checked_dir(home, 0o750).st_gid != gid:
            raise ValueError("Home identity differs from reservation")
    return pw, group


def require_no_mounts(path: pathlib.Path) -> None:
    # st_dev alone cannot detect same-device bind mounts. Check the actual
    # mount namespace before recursion; tenants cannot create new mounts.
    target = str(path)
    for line in pathlib.Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="surrogateescape").splitlines():
        fields = line.split()
        if len(fields) < 6:
            raise ValueError("Malformed mountinfo")
        mount = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), fields[4])
        if mount == target or mount.startswith(target + "/"):
            raise ValueError("Mounted path inside cleanup boundary")


def kill_uid_processes(uid: int) -> None:
    if uid < 1000 or not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
        raise ValueError("Safe UID process cleanup unavailable")
    deadline = time.monotonic() + 3.0
    while True:
        found = False
        for entry in os.listdir("/proc"):
            if not entry.isdigit() or int(entry) == os.getpid():
                continue
            pid = int(entry)
            try:
                # Pin the process before reading its UID. A recycled PID must
                # not cause a signal to reach an unrelated process.
                fd = os.pidfd_open(pid)
            except ProcessLookupError:
                continue
            try:
                try:
                    status = pathlib.Path(f"/proc/{pid}/status").read_text(encoding="ascii", errors="replace")
                except FileNotFoundError:
                    continue
                if any(line.startswith("Uid:") and str(uid) in line.split()[1:5] for line in status.splitlines()):
                    found = True
                    try:
                        signal.pidfd_send_signal(fd, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            finally:
                os.close(fd)
        if not found:
            return
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Processes still active for UID {uid}")
        time.sleep(0.1)


def clear_quota_if_active(acct: str) -> None:
    setquota = shutil.which("setquota") or ("/usr/sbin/setquota" if pathlib.Path("/usr/sbin/setquota").is_file() else "")
    quotaon = shutil.which("quotaon") or ("/usr/sbin/quotaon" if pathlib.Path("/usr/sbin/quotaon").is_file() else "")
    path = HOMES / acct
    if not path.is_dir():
        path = HOMES
    res = subprocess.run(["findmnt", "-no", "TARGET,OPTIONS", "-T", str(path)], check=False, capture_output=True, text=True, timeout=5)
    if res.returncode != 0 or len(res.stdout.splitlines()) != 1 or not res.stdout.strip():
        raise ValueError("Cannot verify filesystem before quota cleanup")
    parts = res.stdout.strip().split(None, 1)
    target = parts[0]
    opts = {o.split("=")[0].strip() for o in (parts[1] if len(parts) > 1 else "").split(",") if o.strip()}
    if not (opts & {"usrquota", "usrjquota", "quota"}):
        return
    if not setquota or not quotaon:
        raise ValueError("Quota tools unavailable; preserve UID until cleanup is verified")
    qcheck = subprocess.run([quotaon, "-pu", target], check=False, capture_output=True, text=True, timeout=5, env={**os.environ, "LC_ALL": "C"})
    # Do not silently release a UID while its old quota may be inherited.
    if "is on" not in qcheck.stdout or "is off" in qcheck.stdout:
        raise ValueError("Cannot verify active user quota before cleanup")
    run([setquota, "-u", acct, "0", "0", "0", "0", target])
    spec = importlib.util.spec_from_file_location("storage_quota_readback", HERE / "check-account-storage.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    q = mod.kernel_quota_record(path, pwd.getpwnam(acct).pw_uid)
    if q.valid & 5 != 5 or any((q.bhard, q.bsoft, q.ihard, q.isoft)):
        raise ValueError("Kernel quota cleanup could not be verified")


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
    require_no_mounts(home)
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
    fd = os.open(bdir / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_gid != 0 or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("Unsafe backup lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        children = list(bdir.iterdir())
        for child in children:
            info = child.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_gid != 0 or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
                raise ValueError(f"Unsafe backup object in {bdir}")
        for child in children:
            if child.name != ".lock":
                child.unlink()
        (bdir / ".lock").unlink()
        bdir.rmdir()
    finally:
        os.close(fd)


def terminate_account(account_id: int) -> dict:
    if not 1 <= account_id <= 999999999:
        raise ValueError("Invalid account ID")
    acct = f"bcacct-{account_id}"
    with hosting_lock():
        verify_termination_db_state(account_id)
        pw, group = verify_managed_identity(account_id)
        for path in (HOMES / acct, MOUNT_BASE / acct, PHP_CONF_BASE / acct, BACKUP_BASE / acct):
            require_no_mounts(path)

        svc = f"bluecloude-php-account@{acct}.service"
        run(["systemctl", "disable", "--now", svc])
        status = run(["systemctl", "show", "-p", "ActiveState", "-p", "UnitFileState", svc]).stdout
        props = dict(line.split("=", 1) for line in status.splitlines() if "=" in line)
        if props.get("ActiveState") != "inactive" or props.get("UnitFileState") not in ("disabled", "static", ""):
            raise ValueError("PHP runtime stop/disable could not be verified")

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
        if pw is not None:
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

        remove_backup_dir(BACKUP_BASE / acct)
        reg = REGISTRY / f"{account_id}.json"
        if os.path.lexists(reg):
            checked_dir(REGISTRY, 0o700)
            checked_file(reg, 0o600)
            reg.unlink()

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
