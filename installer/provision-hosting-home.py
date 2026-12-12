#!/usr/bin/env python3
"""Provision an isolated, non-login OS identity for one enabled hosting account."""
import fcntl
import grp
import json
import os
from pathlib import Path
import pwd
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile

DATABASE = Path("/var/lib/hosting-panel/panel.sqlite3")
HOMES = Path("/home")
REGISTRY = Path("/var/lib/hosting-panel-homes")
LOCK = Path("/run/lock/bluecloude-preview-sites.lock")
NOLOGIN = "/usr/sbin/nologin"


def checked_directory(path, mode=None):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0
            or info.st_mode & 0o022 or (mode is not None and stat.S_IMODE(info.st_mode) != mode)):
        raise ValueError(f"unsafe directory: {path}")
    return info


def lookup(name):
    try:
        return pwd.getpwnam(name)
    except KeyError:
        return None


def group_exists(name):
    try:
        grp.getgrnam(name)
        return True
    except KeyError:
        return False


def write_state(record, state):
    fd, temporary = tempfile.mkstemp(prefix=".account-", dir=REGISTRY)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as output:
            json.dump(state, output)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, record)
        directory = os.open(REGISTRY, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def enabled_account(user_id, native_resume=False):
    info = DATABASE.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("unsafe hosting database")
    with sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True) as db:
        if native_resume and db.execute("SELECT 1 FROM hosting_account_lifecycle l JOIN hosting_account_resume_domains r ON r.user_id=l.user_id JOIN hosting_managed_domains m ON m.domain=r.domain AND m.user_id=r.user_id WHERE l.user_id=? AND l.phase='resuming' AND m.state='pending' AND m.suspended=0 AND m.operation='apply'", (user_id,)).fetchone():
            return True
        return db.execute(
            "SELECT 1 FROM hosting_accounts h JOIN users u ON u.id=h.user_id "
            "WHERE h.user_id=? AND u.enabled=1", (user_id,)
        ).fetchone() is not None


def provision(user_id, native_resume=False):
    if not isinstance(user_id, int) or not 1 <= user_id <= 9223372036854775807:
        raise ValueError("invalid account ID")
    checked_directory(HOMES)
    REGISTRY.mkdir(mode=0o700, exist_ok=True)
    checked_directory(REGISTRY, 0o700)
    name = f"bcacct-{user_id}"
    description = f"BlueCloude managed account {user_id}"
    home = HOMES / name
    record = REGISTRY / f"{user_id}.json"
    with os.fdopen(os.open(LOCK, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as lock:
        info = os.fstat(lock.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
            raise ValueError("unsafe hosting lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not enabled_account(user_id, native_resume):
            raise ValueError("enabled hosting account required")
        account = lookup(name)
        if os.path.lexists(record):
            info = record.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
                    or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
                raise ValueError("unsafe identity registry entry")
            state = json.loads(record.read_text(encoding="ascii"))
            if state.get("user_id") != user_id:
                raise ValueError("invalid account reservation")
        else:
            if account is not None or group_exists(name) or os.path.lexists(home):
                raise ValueError("unmanaged Linux identity or home collision")
            state = {"user_id": user_id}
            write_state(record, state)

        if account is None:
            if "uid" in state or group_exists(name) or os.path.lexists(home):
                raise ValueError("managed account record conflicts with Linux state")
            subprocess.run(
                ["/usr/sbin/useradd", "--no-create-home", "--no-log-init", "--user-group",
                 "--home-dir", str(home), "--shell", NOLOGIN, "--comment", description,
                 "--password", "!", "--", name], check=True
            )
            account = pwd.getpwnam(name)

        group = grp.getgrnam(name)
        if (account.pw_uid < 1000 or account.pw_gid != group.gr_gid or account.pw_dir != str(home)
                or account.pw_shell != NOLOGIN or account.pw_gecos != description
                or any(member != name for member in group.gr_mem)
                or any(other.pw_name != name and
                       (other.pw_uid == account.pw_uid or other.pw_gid == account.pw_gid)
                       for other in pwd.getpwall())):
            raise ValueError("Linux identity conflicts with the account reservation")
        identity = {"user_id": user_id, "uid": account.pw_uid, "gid": account.pw_gid}
        if "uid" in state and state != identity:
            raise ValueError("Linux UID or GID changed")
        if "uid" not in state:
            home.mkdir(mode=0o700, exist_ok=True)
            info = checked_directory(home)
            if info.st_gid not in (0, account.pw_gid) or stat.S_IMODE(info.st_mode) not in (0o700, 0o750):
                raise ValueError("unsafe pending home")
            os.chown(home, 0, account.pw_gid, follow_symlinks=False)
            os.chmod(home, 0o750)
            write_state(record, identity)
        elif checked_directory(home, 0o750).st_gid != account.pw_gid:
            raise ValueError("home group differs from the managed identity")
        return {"linux_name": name, "home": str(home), **identity}


if __name__ == "__main__":
    if os.geteuid() != 0 or len(sys.argv) not in (2,3) or (len(sys.argv)==3 and sys.argv[2]!="--native-resume") or not re.fullmatch(r"[1-9][0-9]{0,18}", sys.argv[1]):
        sys.exit("Usage: sudo python3 -I installer/provision-hosting-home.py ACCOUNT_ID")
    try:
        print(json.dumps(provision(int(sys.argv[1]), len(sys.argv)==3)))
    except (OSError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError) as err:
        sys.exit(f"Hosting home provisioning failed: {err}")
