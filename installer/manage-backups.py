#!/usr/bin/env python3
"""Create, list, restore, and delete per-account backups (.tar.gz + SHA-256 manifest)."""
import argparse
import contextlib
import codecs
import errno
import fcntl
import hashlib
import io
import json
import os
import pathlib
import pwd
import re
import resource
import secrets
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

BACKUP_BASE = pathlib.Path("/var/lib/bluecloude-backups")
DATABASE = pathlib.Path("/var/lib/hosting-panel/panel.sqlite3")
LOCK = pathlib.Path("/run/lock/bluecloude-preview-sites.lock")
BACKUP_ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[a-f0-9]{8}$")
MAX_FILES = 10000
MAX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
MAX_RETENTION = 5
HOME_CONFINEMENT_VERSION = 1
MAX_MEMBERS = MAX_FILES + 64
DB_SOCKET = '/run/mysqld/mysqld.sock'
DB_ADMIN_OPTIONS = ['--no-defaults', '--protocol=socket', f'--socket={DB_SOCKET}', '--user=root']
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    raise SystemExit(1)


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def validate_tar_member(member: tarfile.TarInfo) -> None:
    if not (member.isfile() or member.isdir()):
        raise ValueError(f"Unsupported archive member type: {member.name}")
    name = member.name.rstrip("/")
    if not name or name.startswith("/") or "\\" in name:
        raise ValueError(f"Unsafe archive path: {member.name}")
    parts = name.split("/")
    if len(name) > 4096 or len(parts) > 33 or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"Path traversal in archive: {member.name}")
    if name != "manifest.json" and not name.startswith("files/") and not name.startswith("databases/"):
        raise ValueError(f"Unexpected archive root: {member.name}")


def verify_account_enabled(account_id: int, db_path: pathlib.Path = DATABASE) -> list[str]:
    if not db_path.is_file() or db_path.is_symlink():
        die(f"Invalid SQLite database path: {db_path}")
    with sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        row = conn.execute(
            "SELECT u.enabled, COALESCE(l.phase,'active') FROM hosting_accounts h "
            "JOIN users u ON u.id=h.user_id LEFT JOIN hosting_account_lifecycle l ON l.user_id=h.user_id WHERE h.user_id=?",
            (account_id,),
        ).fetchone()
        if not row or not row[0] or row[1] != 'active':
            die(f"Active hosting account {account_id} required.")
        rows = conn.execute("SELECT db_name FROM hosting_databases WHERE user_id=? AND state='active' ORDER BY db_name", (account_id,)).fetchall()
        names = [r[0] for r in rows]
        if any(not re.fullmatch(rf"bc_{account_id}_[a-z0-9][a-z0-9_]{{0,19}}", name) for name in names):
            die("Invalid managed database name.")
        return names


def private_directory(path: pathlib.Path, create: bool = True) -> None:
    if create:
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            pass
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_gid != 0 or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("Unsafe backup directory")


def account_dir(account_id: int) -> pathlib.Path:
    private_directory(BACKUP_BASE)
    d = BACKUP_BASE / f"bcacct-{account_id}"
    private_directory(d)
    return d


def safe_backup_file(path: pathlib.Path) -> None:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_gid != 0 or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("Unsafe backup file")


def archive_members(tf: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members = []
    seen = {}
    total = 0
    for m in tf:
        validate_tar_member(m)
        name = m.name.rstrip('/')
        if name in seen or len(members) >= MAX_MEMBERS:
            raise ValueError("Duplicate member or archive member limit")
        if name == 'manifest.json' and not m.isfile():
            raise ValueError("Invalid manifest member")
        if name.startswith('databases/') and (not m.isfile() or not re.fullmatch(r'databases/bc_[0-9]+_[a-z0-9_]+\.sql', name)):
            raise ValueError("Invalid database member")
        if name.startswith('files/') and '.logs' in name.split('/')[1:]:
            raise ValueError("Private runtime log path in backup")
        if m.size < 0 or (m.isdir() and m.size != 0):
            raise ValueError("Invalid archive size")
        total += m.size
        if total > MAX_UNCOMPRESSED_BYTES:
            raise ValueError("Archive exceeds uncompressed limit")
        members.append(m)
        seen[name] = m.isdir()
    for name in seen:
        parts = name.split('/')
        if any(seen.get('/'.join(parts[:i])) is False for i in range(1, len(parts))):
            raise ValueError("Archive file is also a parent directory")
    return members


def walk_home(tf: tarfile.TarFile, fd: int, prefix: str = "", device: int | None = None, budget: list[int] | None = None) -> None:
    # Runs only inside the chroot, as the tenant. Pin every directory and file;
    # lstat alone is never authorization to open a path.
    if device is None:
        device = os.fstat(fd).st_dev
    if budget is None:
        budget = [0, 0]
    with os.scandir(fd) as entries:
        for entry in entries:
            name = entry.name
            budget[0] += 1
            if budget[0] > MAX_FILES:
                raise ValueError("Backup exceeds entry limit")
            if name == '.logs':
                continue
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if info.st_dev != device or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                continue
            relative = f"{prefix}/{name}" if prefix else name
            if len(relative.split('/')) > 32:
                raise ValueError("Backup exceeds directory depth")
            child = os.open(name, DIR_FLAGS if stat.S_ISDIR(info.st_mode) else FILE_FLAGS, dir_fd=fd)
            try:
                actual = os.fstat(child)
                if (actual.st_dev, actual.st_ino, stat.S_IFMT(actual.st_mode)) != (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)):
                    raise ValueError("Tenant tree changed during backup")
                ti = tarfile.TarInfo('files/' + relative)
                validate_tar_member(ti)
                ti.mtime = int(actual.st_mtime)
                if stat.S_ISDIR(actual.st_mode):
                    ti.type = tarfile.DIRTYPE
                    ti.mode = 0o750
                    tf.addfile(ti)
                    walk_home(tf, child, relative, device, budget)
                else:
                    budget[1] += actual.st_size
                    if budget[1] > MAX_UNCOMPRESSED_BYTES:
                        raise ValueError("Backup exceeds byte limit")
                    ti.size = actual.st_size
                    ti.mode = actual.st_mode & 0o777
                    with os.fdopen(os.dup(child), 'rb') as fobj:
                        tf.addfile(ti, fobj)
            finally:
                os.close(child)


def restore_home(tf: tarfile.TarFile, root_fd: int) -> None:
    device = os.fstat(root_fd).st_dev
    for m in archive_members(tf):
        if not m.name.startswith('files/'):
            continue
        parts = m.name.rstrip('/').split('/')[1:]
        parent = os.dup(root_fd)
        try:
            directories = parts if m.isdir() else parts[:-1]
            for part in directories:
                # Open existing directories without requiring write access to
                # the immutable, root-owned home itself. Only create a missing
                # child as the tenant, and always reopen with O_NOFOLLOW.
                try:
                    child = os.open(part, DIR_FLAGS, dir_fd=parent)
                except FileNotFoundError:
                    try:
                        os.mkdir(part, mode=0o750, dir_fd=parent)
                    except FileExistsError:
                        pass
                    child = os.open(part, DIR_FLAGS, dir_fd=parent)
                os.close(parent)
                parent = child
                if os.fstat(parent).st_dev != device:
                    raise ValueError("Restore cannot cross filesystem boundary")
            if m.isdir():
                continue
            name = parts[-1]
            try:
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_dev != device:
                    raise ValueError("Unsafe restore destination")
            except FileNotFoundError:
                pass
            temp_name = '.rst-' + secrets.token_hex(16)
            fd = os.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=parent)
            try:
                with os.fdopen(fd, 'wb') as out, tf.extractfile(m) as src:
                    while chunk := src.read(65536):
                        out.write(chunk)
                    out.flush()
                    os.fchmod(out.fileno(), m.mode & 0o644 or 0o600)
                os.replace(temp_name, name, src_dir_fd=parent, dst_dir_fd=parent)
            finally:
                try:
                    os.unlink(temp_name, dir_fd=parent)
                except FileNotFoundError:
                    pass
        finally:
            os.close(parent)


def warm_archive_runtime() -> None:
    # Python can lazily load codecs and compression support. Resolve these
    # before the stdlib becomes inaccessible inside the tenant chroot.
    for encoding in ('ascii', 'utf-8', 'latin-1', 'cp437', sys.getfilesystemencoding()):
        codecs.lookup(encoding)
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w:gz') as archive:
        item = tarfile.TarInfo('files/\u00e9.txt')
        item.size = 1
        archive.addfile(item, io.BytesIO(b'x'))
    data.seek(0)
    with tarfile.open(fileobj=data, mode='r:gz') as archive:
        archive.extractfile(archive.next()).read()


def isolated_home(home: pathlib.Path, uid: int, gid: int, archive_fd: int, restore: bool) -> None:
    """The child retains only the home lock, archive and bounded diagnostic pipe.

    Never report tenant filenames, file content, or arbitrary exception text.
    The parent never reads or writes tenant content directly.
    """
    warm_archive_runtime()
    home_fd = os.open(home, DIR_FLAGS)
    try:
        info = os.fstat(home_fd)
        if uid < 1000 or gid < 1000 or info.st_uid != 0 or info.st_gid != gid or stat.S_IMODE(info.st_mode) != 0o750:
            raise ValueError("Unsafe managed home")
        fcntl.flock(home_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Prepare descriptor inventory and /dev/null while the host is visible.
        # In particular don't rely on procfs access after the privilege drop.
        null_fd = os.open('/dev/null', os.O_RDWR | os.O_CLOEXEC)
        error_r, error_w = os.pipe2(os.O_CLOEXEC)
        try:
            inherited = [int(name) for name in os.listdir('/proc/self/fd')]
            pid = os.fork()
            if pid == 0:
                stage = 'descriptors'
                capability_hint = ''
                try:
                    # Snapshot only fixed capability booleans before chroot;
                    # if a platform denies the identity transition, distinguish
                    # missing capabilities from a denied syscall. Never log
                    # tenant IDs, paths, or arbitrary /proc fields.
                    try:
                        with open('/proc/self/status', encoding='ascii') as status_file:
                            effective = next(line for line in status_file if line.startswith('CapEff:'))
                        cap_eff = int(effective.split()[1], 16)
                        capability_hint = f' setgid_cap={int(bool(cap_eff & (1 << 6)))} setuid_cap={int(bool(cap_eff & (1 << 7)))}'
                    except (OSError, ValueError, StopIteration, IndexError):
                        capability_hint = ' caps=unknown'
                    for fd in inherited:
                        if fd > 2 and fd not in (home_fd, archive_fd, error_w, null_fd):
                            try:
                                os.close(fd)
                            except OSError as exc:
                                if exc.errno != errno.EBADF:
                                    raise
                    for fd in (0, 1, 2):
                        os.dup2(null_fd, fd)
                    if null_fd > 2:
                        os.close(null_fd)
                    # Clear supplementary groups before chroot, when the
                    # host identity context is still available. No tenant data
                    # is accessed until all real/effective/saved IDs are dropped.
                    stage = 'clear-groups'
                    if os.getgroups():
                        os.setgroups([])
                    stage = 'chroot'
                    os.fchdir(home_fd)
                    os.chroot('.')
                    os.chdir('/')
                    stage = 'drop-gid'
                    os.setresgid(gid, gid, gid)
                    stage = 'drop-uid'
                    os.setresuid(uid, uid, uid)
                    stage = 'verify-identity'
                    if os.getresuid() != (uid, uid, uid) or os.getresgid() != (gid, gid, gid) or os.getgroups():
                        raise ValueError('Identity reduction not verified')
                    os.umask(0o027)
                    stage = 'open-home'
                    root_fd = os.open('/', DIR_FLAGS)
                    try:
                        pinned = os.fstat(root_fd)
                        if (pinned.st_dev, pinned.st_ino) != (info.st_dev, info.st_ino):
                            raise ValueError('Home inode changed')
                        stage = 'open-archive'
                        with os.fdopen(os.dup(archive_fd), 'rb' if restore else 'wb') as stream:
                            with tarfile.open(fileobj=stream, mode='r:gz' if restore else 'w:') as tf:
                                stage = 'restore-tree' if restore else 'read-tree'
                                if restore:
                                    restore_home(tf, root_fd)
                                else:
                                    walk_home(tf, root_fd)
                                stage = 'close-archive'
                    finally:
                        os.close(root_fd)
                    os._exit(0)
                except BaseException as exc:
                    # No path, exception string, traceback or tenant input in this channel.
                    category = ('os-error' if isinstance(exc, OSError) else
                                'import-error' if isinstance(exc, ImportError) else
                                'invalid-tree' if isinstance(exc, ValueError) else
                                'archive-error' if isinstance(exc, tarfile.TarError) else 'internal-error')
                    number = exc.errno if isinstance(exc, OSError) and isinstance(exc.errno, int) else 0
                    try:
                        hint = capability_hint if stage in ('clear-groups', 'drop-gid', 'drop-uid', 'verify-identity') else ''
                        os.write(error_w, f'{stage}: {category} errno={number}{hint}'.encode('ascii'))
                    finally:
                        os._exit(1)
            os.close(error_w)
            error_w = -1
            _, status = os.waitpid(pid, 0)
            detail = os.read(error_r, 160).decode('ascii', errors='replace')
            if status != 0:
                if os.WIFSIGNALED(status):
                    detail = f'signal={os.WTERMSIG(status)}'
                raise ValueError(f"Confined home backup/restore failed ({detail or 'unknown child failure'}); inspect tenant permissions or concurrent changes")
        finally:
            if error_w >= 0:
                os.close(error_w)
            os.close(error_r)
            os.close(null_fd)
    finally:
        os.close(home_fd)


def account_home(account_id: int) -> tuple[pathlib.Path, int, int] | None:
    name = f'bcacct-{account_id}'
    home = pathlib.Path('/home') / name
    registry = pathlib.Path('/var/lib/hosting-panel-homes') / f'{account_id}.json'
    if not os.path.lexists(home):
        if os.path.lexists(registry):
            raise ValueError('Registered account home is missing; refusing incomplete backup')
        return None
    pw = pwd.getpwnam(name)
    private_directory(registry.parent, False)
    safe_backup_file(registry)
    if pw.pw_dir != str(home) or json.loads(registry.read_text(encoding='ascii')) != {"user_id": account_id, "uid": pw.pw_uid, "gid": pw.pw_gid}:
        raise ValueError("Unexpected managed home identity")
    return home, pw.pw_uid, pw.pw_gid


def prune_backups(account_id: int, protected: set[str] | None = None) -> None:
    protected = protected or set()
    # Legacy archives may have been collected as root. Do not silently restore
    # or automatically discard them; keep them private for operator review.
    existing = [item for item in list_backups(account_id) if item['restore_eligible']]
    keep = set(protected)
    for item in existing:
        if len(keep) < MAX_RETENTION:
            keep.add(item['backup_id'])
    for item in existing:
        if item['backup_id'] not in keep:
            delete_backup(account_id, item['backup_id'])


def list_backups(account_id: int) -> list[dict]:
    d = BACKUP_BASE / f"bcacct-{account_id}"
    if not os.path.lexists(d):
        return []
    private_directory(BACKUP_BASE, False)
    private_directory(d, False)
    items = []
    for p in d.iterdir():
        if p.suffix == ".json" and not p.is_symlink() and BACKUP_ID_RE.match(p.stem):
            try:
                safe_backup_file(p)
                safe_backup_file(d / f"{p.stem}.tar.gz")
                m = json.loads(p.read_text(encoding="utf-8"))
                if m.get("account_id") == account_id and m.get("backup_id") == p.stem:
                    m["restore_eligible"] = m.get("home_confinement") == HOME_CONFINEMENT_VERSION
                    items.append(m)
            except Exception:
                pass
    items.sort(key=lambda x: x.get("created_at", 0), reverse=True)
    return items


def run_sql(sql: str) -> None:
    res = subprocess.run(["mariadb", *DB_ADMIN_OPTIONS, "--batch", "--skip-column-names"], input=sql, text=True, capture_output=True, timeout=15, check=False)
    if res.returncode != 0:
        die(f"MariaDB administrative command failed (exit {res.returncode}).")


def bounded_dump(db_name: str, remaining: int) -> bytes:
    if remaining <= 0:
        raise ValueError("Backup exceeds uncompressed limit")
    # Bound output on disk while the dump is running, not after buffering it
    # in RAM. The subprocess is single-purpose and cannot grow either file.
    def cap_output():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (remaining + 1, remaining + 1))
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        result = subprocess.run(
            ["mariadb-dump", *DB_ADMIN_OPTIONS, "--single-transaction", "--routines", "--triggers", "--no-tablespaces", "--quick", "--", db_name],
            stdin=subprocess.DEVNULL, stdout=output, stderr=errors, preexec_fn=cap_output, timeout=45, check=False,
        )
        if result.returncode or os.fstat(output.fileno()).st_size > remaining:
            raise ValueError("Database dump failed or exceeds backup size limit")
        output.seek(0)
        return output.read(remaining + 1)


def create_backup(account_id: int, prune: bool = True) -> dict:
    active_dbs = verify_account_enabled(account_id)
    home = account_home(account_id)
    bdir = account_dir(account_id)
    backup_id = time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + secrets.token_hex(4)
    created_at = int(time.time())

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = pathlib.Path(tmp)
        tar_tmp = tmp_path / f"{backup_id}.tar.gz"
        total_bytes = 0
        file_count = 0
        dumped_dbs: list[str] = []

        with tarfile.open(tar_tmp, "w:gz") as tf:
            if home is not None:
                with tempfile.TemporaryFile() as home_archive:
                    isolated_home(*home, home_archive.fileno(), False)
                    home_archive.seek(0)
                    with tarfile.open(fileobj=home_archive, mode='r:') as source:
                        for ti in archive_members(source):
                            if not ti.name.startswith('files/'):
                                raise ValueError("Unexpected confined archive member")
                            if ti.isfile():
                                total_bytes += ti.size
                                file_count += 1
                                with source.extractfile(ti) as fobj:
                                    tf.addfile(ti, fobj)
                            else:
                                tf.addfile(ti)

            for db_name in active_dbs:
                raw = bounded_dump(db_name, MAX_UNCOMPRESSED_BYTES - total_bytes)
                total_bytes += len(raw)
                ti = tarfile.TarInfo(f"databases/{db_name}.sql")
                ti.size = len(raw)
                ti.mode = 0o600
                tf.addfile(ti, io.BytesIO(raw))
                dumped_dbs.append(db_name)

            meta_raw = json.dumps({
                "backup_id": backup_id,
                "home_confinement": HOME_CONFINEMENT_VERSION,
                "account_id": account_id,
                "created_at": created_at,
                "files_count": file_count,
                "databases": dumped_dbs,
            }).encode("utf-8")
            ti = tarfile.TarInfo("manifest.json")
            ti.size = len(meta_raw)
            ti.mode = 0o600
            tf.addfile(ti, io.BytesIO(meta_raw))

        with tarfile.open(tar_tmp, "r:gz") as check:
            archive_members(check)
        digest = sha256_file(tar_tmp)
        size_bytes = tar_tmp.stat().st_size
        manifest = {
            "backup_id": backup_id,
            "home_confinement": HOME_CONFINEMENT_VERSION,
            "account_id": account_id,
            "created_at": created_at,
            "size_bytes": size_bytes,
            "files_count": file_count,
            "databases": dumped_dbs,
            "sha256": digest,
        }
        final_tar = bdir / f"{backup_id}.tar.gz"
        final_json = bdir / f"{backup_id}.json"
        fd, stage_tar = tempfile.mkstemp(prefix=".bkp-", dir=bdir)
        os.close(fd)
        with open(stage_tar, "wb") as out, tar_tmp.open("rb") as src:
            while buf := src.read(65536):
                out.write(buf)
        os.chmod(stage_tar, 0o600)
        os.replace(stage_tar, final_tar)

        fd2, stage_json = tempfile.mkstemp(prefix=".bkp-", dir=bdir)
        with os.fdopen(fd2, "w", encoding="utf-8") as jf:
            json.dump(manifest, jf)
        os.chmod(stage_json, 0o600)
        os.replace(stage_json, final_json)

    if prune:
        prune_backups(account_id, {backup_id})
    return manifest


def verify_restore_quota(account_id: int, file_members: list[tarfile.TarInfo], db_path: pathlib.Path = DATABASE) -> None:
    if not db_path.is_file() or db_path.is_symlink():
        return
    with sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(hosting_accounts)").fetchall()}
        if "disk_quota_mb" not in cols or "inode_quota" not in cols:
            return
        row = conn.execute("SELECT disk_quota_mb, inode_quota FROM hosting_accounts WHERE user_id=?", (account_id,)).fetchone()
    if not row:
        return
    disk_mb, inode_quota = int(row[0]), int(row[1])
    total_bytes = sum(m.size for m in file_members if m.isfile())
    total_inodes = len(file_members) + 1
    if total_bytes > disk_mb * 1024 * 1024 or total_inodes > inode_quota:
        die("Backup exceeds account disk or inode quota.")


def verify_download(account_id: int, backup_id: str) -> dict:
    if not BACKUP_ID_RE.match(backup_id):
        die("Invalid backup ID.")
    bdir = BACKUP_BASE / f"bcacct-{account_id}"
    if not os.path.lexists(BACKUP_BASE) or not os.path.lexists(bdir):
        die("Backup not found.")
    private_directory(BACKUP_BASE, False)
    private_directory(bdir, False)
    tar_path = bdir / f"{backup_id}.tar.gz"
    json_path = bdir / f"{backup_id}.json"
    if not os.path.lexists(tar_path) or not os.path.lexists(json_path):
        die("Backup not found.")
    safe_backup_file(tar_path)
    safe_backup_file(json_path)
    manifest = json.loads(json_path.read_text(encoding="utf-8"))
    size_bytes = tar_path.lstat().st_size
    if (
        manifest.get("account_id") != account_id
        or manifest.get("backup_id") != backup_id
        or manifest.get("size_bytes") != size_bytes
        or sha256_file(tar_path) != manifest.get("sha256")
    ):
        die("Backup integrity check failed.")
    return {
        "backup_id": backup_id,
        "account_id": account_id,
        "archive_path": str(tar_path),
        "filename": f"bcacct-{account_id}-{backup_id}.tar.gz",
        "size_bytes": size_bytes,
        "sha256": manifest["sha256"],
    }


def restore_backup(account_id: int, backup_id: str) -> dict:
    if not BACKUP_ID_RE.match(backup_id):
        die("Invalid backup ID.")
    active_dbs = set(verify_account_enabled(account_id))
    bdir = account_dir(account_id)
    tar_path = bdir / f"{backup_id}.tar.gz"
    json_path = bdir / f"{backup_id}.json"
    safe_backup_file(tar_path)
    safe_backup_file(json_path)
    manifest = json.loads(json_path.read_text(encoding="utf-8"))
    if manifest.get("account_id") != account_id or manifest.get("backup_id") != backup_id or sha256_file(tar_path) != manifest.get("sha256"):
        die("Backup integrity check failed.")

    if manifest.get("home_confinement") != HOME_CONFINEMENT_VERSION:
        die("Legacy backup requires operator review; automatic restore is disabled.")
    with tarfile.open(tar_path, "r:gz") as tf:
        members = archive_members(tf)
        inner = next((m for m in members if m.name == 'manifest.json'), None)
        if inner is None or inner.size > 65536:
            die("Backup manifest member is missing or invalid.")
        with tf.extractfile(inner) as meta_file:
            meta = json.load(meta_file)
        if (meta.get('home_confinement'), meta.get('account_id'), meta.get('backup_id')) != (HOME_CONFINEMENT_VERSION, account_id, backup_id):
            die("Backup internal manifest does not match the selected account and format.")
    if any(m.name.startswith('databases/') and m.name[len('databases/'):-4] not in active_dbs for m in members):
        die("Backup contains a database no longer owned and active.")
    file_members = [m for m in members if m.name.startswith('files/')]
    if file_members:
        verify_restore_quota(account_id, file_members)
    home = account_home(account_id) if file_members else None
    if file_members and home is None:
        die("Account home is not provisioned.")

    # Do not let retention remove the selected source or the recovery point.
    # If restore fails, leave both and defer pruning to a later successful backup.
    recovery = create_backup(account_id, prune=False)
    if home is not None:
        with tar_path.open('rb') as source:
            isolated_home(*home, source.fileno(), True)
    files_restored = sum(m.isfile() for m in file_members)
    dbs_restored: list[str] = []

    with tarfile.open(tar_path, "r:gz") as tf:
        for m in tf.getmembers():
            if m.name.startswith("databases/") and m.name.endswith(".sql") and m.isfile():
                db_name = m.name[len("databases/"):-4]
                if db_name not in active_dbs:
                    continue
                fobj = tf.extractfile(m)
                if fobj is None:
                    continue
                raw_sql = fobj.read()
                tmp_user = f"bc_rst_{secrets.token_hex(6)}"
                alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
                tmp_pw = "".join(secrets.choice(alphabet) for _ in range(32))
                escaped_db = db_name.replace("_", r"\_")
                try:
                    run_sql(
                        f"CREATE USER '{tmp_user}'@'localhost' IDENTIFIED BY '{tmp_pw}';\n"
                        f"GRANT ALL PRIVILEGES ON `{escaped_db}`.* TO '{tmp_user}'@'localhost';\n"
                        "FLUSH PRIVILEGES;\n"
                    )
                    # --binary-mode disables client-side commands in batch input.
                    # Use a private option file rather than a password in argv.
                    with tempfile.NamedTemporaryFile(mode='w', encoding='ascii') as options:
                        options.write(f"[client]\nuser={tmp_user}\npassword={tmp_pw}\n")
                        options.flush()
                        res = subprocess.run(
                            ["mariadb", f"--defaults-file={options.name}", "--batch", "--binary-mode", "--local-infile=0", "--protocol=socket", f"--socket={DB_SOCKET}", db_name],
                            input=raw_sql, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=55, check=False,
                        )
                    if res.returncode != 0:
                        die(f"Database restore failed for {db_name}")
                    dbs_restored.append(db_name)
                finally:
                    run_sql(f"DROP USER IF EXISTS '{tmp_user}'@'localhost';\nFLUSH PRIVILEGES;\n")

    prune_backups(account_id, {backup_id, recovery["backup_id"]})
    return {"restored": True, "backup_id": backup_id, "files_restored": files_restored, "databases_restored": dbs_restored}


def delete_backup(account_id: int, backup_id: str) -> dict:
    if not BACKUP_ID_RE.match(backup_id):
        die("Invalid backup ID.")
    bdir = BACKUP_BASE / f"bcacct-{account_id}"
    if not os.path.lexists(bdir):
        return {"deleted": True, "backup_id": backup_id}
    private_directory(BACKUP_BASE, False)
    private_directory(bdir, False)
    for ext in (".tar.gz", ".json"):
        p = bdir / f"{backup_id}{ext}"
        if os.path.lexists(p):
            safe_backup_file(p)
            p.unlink()
    return {"deleted": True, "backup_id": backup_id}


@contextlib.contextmanager
def backup_lock(account_id: int):
    d = account_dir(account_id)
    fd = os.open(d / '.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_gid != 0 or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("Unsafe backup lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def run_scheduled(db_path: pathlib.Path = DATABASE) -> dict:
    if not db_path.is_file() or db_path.is_symlink():
        return {"backed_up": [], "busy": [], "failed": []}
    with sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        has_lc = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hosting_account_lifecycle'").fetchone()
        lc_sql = " AND NOT EXISTS(SELECT 1 FROM hosting_account_lifecycle l WHERE l.user_id=h.user_id AND l.phase<>'active')" if has_lc else ""
        aids = [int(r[0]) for r in conn.execute("SELECT h.user_id FROM hosting_accounts h JOIN users u ON u.id=h.user_id WHERE u.enabled=1" + lc_sql + " ORDER BY h.user_id").fetchall()]
    report = {"backed_up": [], "busy": [], "failed": []}
    for aid in aids:
        fd = os.open(LOCK, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
                raise ValueError("Unsafe hosting lock")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                report["busy"].append(aid)
                continue
            try:
                with backup_lock(aid):
                    create_backup(aid)
                report["backed_up"].append(aid)
            except BlockingIOError:
                report["busy"].append(aid)
            except (Exception, SystemExit) as exc:
                report["failed"].append({"account_id": aid, "error": str(exc)})
        finally:
            os.close(fd)
    return report


def main() -> int:
    if os.geteuid() != 0:
        die("Run as root.")
    parser = argparse.ArgumentParser(description="Manage per-account backups.")
    parser.add_argument("action", choices=("list", "create", "restore", "delete", "verify_download", "scheduled"))
    parser.add_argument("account_id", nargs="?", type=int, default=0)
    parser.add_argument("backup_id", nargs="?", default="")
    parser.add_argument("--operator", action="store_true", help="Acquire the global hosting mutation lock for local root operations")
    args = parser.parse_args()
    if args.action == "scheduled":
        if args.operator or args.account_id or args.backup_id:
            die("Invalid scheduled arguments.")
        rep = run_scheduled()
        print(json.dumps(rep))
        return 1 if rep["failed"] else 0
    if not 1 <= args.account_id <= 999999999:
        die("Invalid account ID.")
    if args.action in ('list', 'create') and args.backup_id:
        die('Unexpected backup ID.')
    if args.action in ('restore', 'delete', 'verify_download') and not BACKUP_ID_RE.fullmatch(args.backup_id):
        die('Invalid backup ID.')
    with contextlib.ExitStack() as stack:
        if args.operator and args.action != 'list':
            fd = os.open(LOCK, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
                die('Unsafe hosting lock.')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                die('Hosting operation in progress; no changes made.')
            verify_account_enabled(args.account_id)
        if args.action == 'list':
            print(json.dumps({'backups': list_backups(args.account_id)}))
        elif args.action == 'verify_download':
            bdir = BACKUP_BASE / f"bcacct-{args.account_id}"
            if not os.path.lexists(bdir):
                die("Backup not found.")
            stack.enter_context(backup_lock(args.account_id))
            print(json.dumps(verify_download(args.account_id, args.backup_id)))
        else:
            stack.enter_context(backup_lock(args.account_id))
            if args.action == "create":
                print(json.dumps(create_backup(args.account_id)))
            elif args.action == "restore":
                print(json.dumps(restore_backup(args.account_id, args.backup_id)))
            elif args.action == "delete":
                print(json.dumps(delete_backup(args.account_id, args.backup_id)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
