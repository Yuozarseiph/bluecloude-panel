#!/usr/bin/python3
"""Native account Home File Manager worker over a dedicated Unix socket.
Validates account_id, verifies /home/bcacct-<id>, and immediately drops OS
privileges to (bcacct-<id>, bcacct-<id>) before touching any tenant file.
"""
import codecs
import contextlib
import sqlite3
import datetime
import fcntl
import json
import importlib.util
import os
import pathlib
import pwd
import re
import secrets
import shutil
import stat
import sys
import tempfile
import traceback
import zipfile

# Load only the fixed sibling helper before entering the tenant chroot.
_usage_spec = importlib.util.spec_from_file_location("bluecloude_storage", pathlib.Path(__file__).with_name("check-account-storage.py"))
_usage = importlib.util.module_from_spec(_usage_spec)
_usage_spec.loader.exec_module(_usage)

MAX_UPLOAD_BYTES = 64 * 1024 * 1024       # 64 MiB streaming upload
MAX_DOWNLOAD_BYTES = 128 * 1024 * 1024    # 128 MiB streaming download
MAX_EDIT_BYTES = 2 * 1024 * 1024          # 2 MiB text editor
MAX_EXTRACT_FILES = 10000                 # WordPress ~3500 files
MAX_EXTRACT_BYTES = 256 * 1024 * 1024     # 256 MiB uncompressed ZIP
TRASH_DIR = ".bluecloude-trash"
TRASH_MANIFEST = ".manifest.json"
CHUNK = 65536
DISPLAY_HOME = None


def respond(payload: dict, raw_body: bytes | None = None) -> None:
    line = (json.dumps(payload) + "\n").encode("utf-8")
    sys.stdout.buffer.write(line)
    if raw_body is not None:
        sys.stdout.buffer.write(raw_body)
    sys.stdout.buffer.flush()


def fail(code: str, detail: str = "") -> None:
    out = {"status": "error", "error": code}
    if detail:
        out["detail"] = detail
    respond(out)
    raise SystemExit(0)


def validate_rel(rel: str, allow_root: bool = False) -> str:
    if not isinstance(rel, str) or "\x00" in rel or rel.startswith("/") or len(rel) > 1024:
        fail("invalid_path")
    cleaned = rel.strip("/")
    if not cleaned:
        if allow_root:
            return ""
        fail("invalid_path")
    parts = cleaned.split("/")
    if len(parts) > 32:
        fail("invalid_path")
    for p in parts:
        if p in ("", ".", ".."):
            fail("invalid_path")
    return "/".join(parts)


def resolve_inside(home: pathlib.Path, rel: str, allow_root: bool = False, allow_trash: bool = False) -> pathlib.Path:
    norm = validate_rel(rel, allow_root=allow_root)
    if not norm:
        return home
    if not allow_trash and (norm == TRASH_DIR or norm.startswith(TRASH_DIR + "/")):
        fail("protected_path")
    cur = home
    for part in norm.split("/"):
        nxt = cur / part
        if nxt.is_symlink():
            fail("symlink_denied")
        cur = nxt
    resolved = pathlib.Path(os.path.realpath(cur))
    if resolved != home and home not in resolved.parents:
        fail("path_escape")
    return cur


def measure_usage(home: pathlib.Path, *, deduplicate=True) -> tuple[int, int]:
    try:
        _, logical, inodes = _usage.measure_tree(home, deduplicate=deduplicate, reject_mounts=True)
        return logical, inodes
    except (OSError, ValueError):
        fail("storage_usage_unavailable")


def op_usage(home: pathlib.Path, kernel_quota_enforced: bool = False) -> None:
    try:
        allocated, logical, inodes = _usage.measure_tree(home, reject_mounts=True)
    except (OSError, ValueError):
        fail("storage_usage_unavailable")
    respond({"status": "ok", "allocated_bytes": allocated, "logical_bytes": logical, "inodes_used": inodes, "kernel_quota_enforced": kernel_quota_enforced})


def enforce_quota(home: pathlib.Path, disk_quota_mb: int, inode_quota: int, add_bytes: int = 0, add_inodes: int = 0) -> None:
    if disk_quota_mb <= 0 and inode_quota <= 0:
        return
    cur_bytes, cur_inodes = measure_usage(home)
    if disk_quota_mb > 0 and (cur_bytes + add_bytes) > disk_quota_mb * 1024 * 1024:
        fail("storage_quota_exceeded")
    if inode_quota > 0 and (cur_inodes + add_inodes) > inode_quota:
        fail("inode_quota_exceeded")


def load_trash_manifest(home: pathlib.Path) -> list[dict]:
    mf = home / TRASH_DIR / TRASH_MANIFEST
    if not mf.is_file() or mf.is_symlink():
        return []
    if mf.stat().st_size > 4 * 1024 * 1024:
        fail("invalid_request")
    try:
        data = json.loads(mf.read_text(encoding="utf-8"))
        if not isinstance(data, list) or len(data) > 10000:
            fail("invalid_request")
        for item in data:
            if not isinstance(item, dict) or not re.fullmatch(r"[0-9a-f]{16}", str(item.get("id", ""))):
                fail("invalid_request")
            stored = item.get("stored", "")
            if not isinstance(stored, str) or "/" in stored or "\x00" in stored or not stored.startswith(item["id"] + "-"):
                fail("invalid_request")
        return data
    except Exception:
        return []


def save_trash_manifest(home: pathlib.Path, items: list[dict]) -> None:
    tdir = home / TRASH_DIR
    tdir.mkdir(mode=0o700, exist_ok=True)
    mf = tdir / TRASH_MANIFEST
    tmp = tdir / f".manifest.{secrets.token_hex(6)}.tmp"
    tmp.write_text(json.dumps(items), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, mf)


def read_exact_to_file(expected: int, dst_file) -> int:
    remaining = expected
    written = 0
    while remaining > 0:
        chunk = sys.stdin.buffer.read(min(CHUNK, remaining))
        if not chunk:
            fail("unexpected_eof")
        dst_file.write(chunk)
        written += len(chunk)
        remaining -= len(chunk)
    return written


def op_list(home: pathlib.Path, req: dict) -> None:
    rel = req.get("path", "")
    include_hidden = bool(req.get("include_hidden", False))
    target = resolve_inside(home, rel, allow_root=True)
    if not target.is_dir():
        fail("not_found")
    entries = []
    with os.scandir(target) as it:
        for entry in it:
            name = entry.name
            if name == TRASH_DIR:
                continue
            if not include_hidden and name.startswith("."):
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                continue
            is_dir = stat.S_ISDIR(st.st_mode)
            if not is_dir and not stat.S_ISREG(st.st_mode):
                continue
            epath = f"{rel.strip('/')}/{name}".lstrip("/")
            entries.append({
                "name": name,
                "path": epath,
                "is_dir": is_dir,
                "size": 0 if is_dir else st.st_size,
                "mode": f"{stat.S_IMODE(st.st_mode):04o}",
                "mtime": int(st.st_mtime),
            })
    entries.sort(key=lambda e: (not e["is_dir"], e["name"].lower()))
    trash_count = len(load_trash_manifest(home))
    respond({
        "status": "ok",
        "home": DISPLAY_HOME or str(home),
        "path": rel.strip("/"),
        "entries": entries,
        "trash_count": trash_count,
    })


def op_mkdir(home: pathlib.Path, req: dict, disk_mb: int, inode_q: int) -> None:
    enforce_quota(home, disk_mb, inode_q, 0, 1)
    target = resolve_inside(home, req.get("path", ""))
    if target.exists():
        fail("already_exists")
    # The account home is intentionally root-owned and non-writable.
    # Native domain provisioning creates top-level document roots through
    # its validated privileged helper, never through the tenant file worker.
    if target.parent == home:
        fail("protected_path")
    if not target.parent.is_dir():
        fail("not_found")
    target.mkdir(mode=0o700 if target.name.startswith(".") else 0o755)
    respond({"status": "ok"})


def op_create(home: pathlib.Path, req: dict, disk_mb: int, inode_q: int) -> None:
    content = req.get("content", "")
    if not isinstance(content, str):
        fail("invalid_request")
    raw = content.encode("utf-8")
    if len(raw) > MAX_EDIT_BYTES:
        fail("file_too_large")
    enforce_quota(home, disk_mb, inode_q, len(raw), 1)
    target = resolve_inside(home, req.get("path", ""))
    if target.exists():
        fail("already_exists")
    if not target.parent.is_dir():
        fail("not_found")
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600 if target.name.startswith(".") else 0o644)
    try:
        os.write(fd, raw)
    finally:
        os.close(fd)
    respond({"status": "ok"})


def open_regular(target: pathlib.Path):
    fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        fail("invalid_path")
    return os.fdopen(fd, "rb"), st


def op_read(home: pathlib.Path, req: dict) -> None:
    target = resolve_inside(home, req.get("path", ""))
    if not target.is_file() or target.is_symlink():
        fail("not_found")
    fh, st = open_regular(target)
    with fh:
        if st.st_size > MAX_EDIT_BYTES:
            fail("file_too_large")
        raw = fh.read(MAX_EDIT_BYTES + 1)
    if len(raw) > MAX_EDIT_BYTES:
        fail("file_too_large")
    if b"\x00" in raw:
        fail("binary_file")
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        fail("binary_file")
    respond({"status": "ok", "content_length": len(raw), "size": len(raw)}, raw)


def op_download(home: pathlib.Path, req: dict) -> None:
    target = resolve_inside(home, req.get("path", ""))
    if not target.is_file() or target.is_symlink():
        fail("not_found")
    fh, st = open_regular(target)
    with fh:
        if st.st_size > MAX_DOWNLOAD_BYTES:
            fail("file_too_large")
        header = (json.dumps({"status": "ok", "content_length": st.st_size, "name": target.name}) + "\n").encode("utf-8")
        sys.stdout.buffer.write(header)
        remaining = st.st_size
        while remaining:
            buf = fh.read(min(CHUNK, remaining))
            if not buf:
                break
            remaining -= len(buf)
            sys.stdout.buffer.write(buf)
    sys.stdout.buffer.flush()


def op_upload_or_write(home: pathlib.Path, req: dict, disk_mb: int, inode_q: int, is_write: bool) -> None:
    length = req.get("content_length")
    max_len = MAX_EDIT_BYTES if is_write else MAX_UPLOAD_BYTES
    if not isinstance(length, int) or isinstance(length, bool) or length < 0 or length > max_len:
        fail("file_too_large")
    target = resolve_inside(home, req.get("path", ""))
    if not target.parent.is_dir():
        fail("not_found")
    if target.is_dir():
        fail("is_directory")
    prev_size = target.stat().st_size if target.is_file() else 0
    delta_bytes = max(0, length - prev_size)
    delta_inodes = 0 if target.exists() else 1
    enforce_quota(home, disk_mb, inode_q, delta_bytes, delta_inodes)
    mode = stat.S_IMODE(target.stat().st_mode) if target.is_file() else 0o644
    if target.name.startswith("."):
        mode = 0o600
    tmp_path = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=".bc-up-", dir=str(target.parent))
        tmp_path = pathlib.Path(tmp_name)
        with os.fdopen(fd, "wb") as fh:
            read_exact_to_file(length, fh)
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, target)
        tmp_path = None
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    respond({"status": "ok", "size": length})


def op_chmod(home: pathlib.Path, req: dict) -> None:
    target = resolve_inside(home, req.get("path", ""))
    if not target.exists():
        fail("not_found")
    mode_str = req.get("mode", "")
    if not isinstance(mode_str, str) or len(mode_str) not in (3, 4) or any(c not in "01234567" for c in mode_str):
        fail("invalid_mode")
    mode_val = int(mode_str, 8)
    if mode_val > 0o777:
        fail("invalid_mode")
    os.chmod(target, mode_val)
    respond({"status": "ok", "mode": f"{mode_val:04o}"})


def op_move(home: pathlib.Path, req: dict) -> None:
    src = resolve_inside(home, req.get("path", ""))
    dst = resolve_inside(home, req.get("destination", ""))
    if not src.exists():
        fail("not_found")
    if dst.exists():
        fail("already_exists")
    if not dst.parent.is_dir():
        fail("not_found")
    if src == dst or src in dst.parents:
        fail("invalid_destination")
    shutil.move(str(src), str(dst))
    respond({"status": "ok"})


def copy_tree_safe(src: pathlib.Path, dst: pathlib.Path) -> None:
    if src.is_symlink():
        return
    if src.is_file():
        shutil.copy2(src, dst, follow_symlinks=False)
        return
    dst.mkdir(mode=stat.S_IMODE(src.stat().st_mode))
    with os.scandir(src) as it:
        for entry in it:
            if entry.is_symlink():
                continue
            copy_tree_safe(pathlib.Path(entry.path), dst / entry.name)


def op_copy(home: pathlib.Path, req: dict, disk_mb: int, inode_q: int) -> None:
    src = resolve_inside(home, req.get("path", ""))
    dst = resolve_inside(home, req.get("destination", ""))
    if not src.exists():
        fail("not_found")
    if dst.exists():
        fail("already_exists")
    if not dst.parent.is_dir():
        fail("not_found")
    if src == dst or src in dst.parents:
        fail("invalid_destination")
    add_b, add_i = (src.stat().st_size, 1) if src.is_file() else measure_usage(src, deduplicate=False)
    enforce_quota(home, disk_mb, inode_q, add_b, add_i)
    copy_tree_safe(src, dst)
    respond({"status": "ok"})


def op_trash(home: pathlib.Path, req: dict) -> None:
    paths = req.get("paths")
    if not isinstance(paths, list) or not paths or len(paths) > 64:
        fail("invalid_request")
    tdir = home / TRASH_DIR
    tdir.mkdir(mode=0o700, exist_ok=True)
    items = load_trash_manifest(home)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    for p in paths:
        norm = validate_rel(p)
        src = resolve_inside(home, norm)
        if not src.exists():
            continue
        tid = secrets.token_hex(8)
        stored = tdir / f"{tid}-{src.name}"
        is_dir = src.is_dir()
        size = 0 if is_dir else src.stat().st_size
        shutil.move(str(src), str(stored))
        items.append({
            "id": tid,
            "name": src.name,
            "stored": stored.name,
            "original_path": norm,
            "deleted_at": now,
            "is_dir": is_dir,
            "size": size,
        })
    save_trash_manifest(home, items)
    respond({"status": "ok", "trash_count": len(items)})


def op_list_trash(home: pathlib.Path) -> None:
    items = load_trash_manifest(home)
    respond({"status": "ok", "items": items})


def op_restore_trash(home: pathlib.Path, req: dict) -> None:
    tid = req.get("trash_id", "")
    if not isinstance(tid, str) or not tid:
        fail("invalid_request")
    items = load_trash_manifest(home)
    found = None
    rest = []
    for item in items:
        if item.get("id") == tid and found is None:
            found = item
        else:
            rest.append(item)
    if not found:
        fail("not_found")
    src = home / TRASH_DIR / found["stored"]
    dst = resolve_inside(home, found["original_path"])
    if not src.exists():
        save_trash_manifest(home, rest)
        fail("not_found")
    if dst.exists():
        fail("already_exists")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    save_trash_manifest(home, rest)
    respond({"status": "ok", "trash_count": len(rest)})


def op_delete(home: pathlib.Path, req: dict) -> None:
    if req.get("empty_trash"):
        tdir = home / TRASH_DIR
        if tdir.is_dir():
            for child in tdir.iterdir():
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
                else:
                    child.unlink(missing_ok=True)
        save_trash_manifest(home, [])
        respond({"status": "ok", "trash_count": 0})
        return
    tid = req.get("trash_id")
    if isinstance(tid, str) and tid:
        items = load_trash_manifest(home)
        rest = []
        for item in items:
            if item.get("id") == tid:
                p = home / TRASH_DIR / item["stored"]
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p)
                else:
                    p.unlink(missing_ok=True)
            else:
                rest.append(item)
        save_trash_manifest(home, rest)
        respond({"status": "ok", "trash_count": len(rest)})
        return
    paths = req.get("paths")
    if not isinstance(paths, list) or not paths or len(paths) > 64:
        fail("invalid_request")
    for p in paths:
        target = resolve_inside(home, p)
        if not target.exists():
            continue
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
    respond({"status": "ok"})


def op_compress(home: pathlib.Path, req: dict, disk_mb: int, inode_q: int) -> None:
    paths = req.get("paths")
    dest_rel = req.get("destination", "")
    if not isinstance(paths, list) or not paths or len(paths) > 64:
        fail("invalid_request")
    dst = resolve_inside(home, dest_rel)
    if not dst.name.lower().endswith(".zip"):
        fail("invalid_destination")
    if dst.exists():
        fail("already_exists")
    if not dst.parent.is_dir():
        fail("not_found")
    enforce_quota(home, disk_mb, inode_q, 4096, 1)
    tmp_path = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=".bc-zip-", dir=str(dst.parent))
        os.close(fd)
        tmp_path = pathlib.Path(tmp_name)
        count = 0
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for p in paths:
                src = resolve_inside(home, p)
                if not src.exists():
                    continue
                if src.is_file():
                    zf.write(src, arcname=src.name)
                    count += 1
                elif src.is_dir():
                    base = src.parent
                    for root, dirs, files in os.walk(src, followlinks=False):
                        rp = pathlib.Path(root)
                        dirs[:] = [d for d in dirs if not (rp / d).is_symlink()]
                        for fn in files:
                            fp = rp / fn
                            if fp.is_symlink():
                                continue
                            count += 1
                            if count > MAX_EXTRACT_FILES:
                                fail("archive_too_many_files")
                            zf.write(fp, arcname=str(fp.relative_to(base)))
        enforce_quota(home, disk_mb, inode_q, tmp_path.stat().st_size, 1)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, dst)
        tmp_path = None
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    respond({"status": "ok", "size": dst.stat().st_size})


def op_extract(home: pathlib.Path, req: dict, disk_mb: int, inode_q: int) -> None:
    src = resolve_inside(home, req.get("path", ""))
    dst_rel = req.get("destination", "")
    strip_top = bool(req.get("strip_top_dir", False))
    dst = resolve_inside(home, dst_rel, allow_root=True)
    if not src.is_file() or not src.name.lower().endswith(".zip"):
        fail("not_found")
    if not dst.is_dir():
        fail("not_found")
    try:
        with zipfile.ZipFile(src, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_EXTRACT_FILES:
                fail("archive_too_many_files")
            total_uncompressed = 0
            for info in infos:
                mode = (info.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    fail("symlink_denied")
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_EXTRACT_BYTES:
                    fail("archive_too_large")
                clean = info.filename.replace("\\", "/").strip("/")
                if not clean:
                    continue
                if info.filename.startswith("/") or any(seg in ("", ".", "..") for seg in clean.split("/")):
                    fail("invalid_archive")
                if clean == TRASH_DIR or clean.startswith(TRASH_DIR + "/"):
                    fail("protected_path")
            enforce_quota(home, disk_mb, inode_q, total_uncompressed, len(infos))
            for info in infos:
                clean = info.filename.replace("\\", "/").strip("/")
                if not clean:
                    continue
                if strip_top:
                    parts = clean.split("/", 1)
                    if len(parts) < 2 or not parts[1]:
                        continue
                    clean = parts[1]
                target_rel = f"{dst_rel.strip('/')}/{clean}".lstrip("/")
                target = resolve_inside(home, target_rel)
                if info.is_dir():
                    target.mkdir(parents=True, mode=0o755, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
                    if target.is_symlink():
                        fail("symlink_denied")
                    with zf.open(info, "r") as zsrc, open(target, "wb") as zout:
                        shutil.copyfileobj(zsrc, zout, CHUNK)
                    os.chmod(target, 0o644)
    except zipfile.BadZipFile:
        fail("invalid_archive")
    respond({"status": "ok"})


def enter_account_home(home: pathlib.Path, uid: int, gid: int, *, prepare=True):
    """Pin a verified home inode, serialize File Manager operations, and chroot
    before dropping privileges. Tenant path races cannot reach the host FS.
    The lock is advisory for this worker only; PHP writes need kernel quotas.
    """
    global DISPLAY_HOME
    # ZIP metadata may need CP437 after the system Python library is hidden.
    codecs.lookup("cp437")
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    st = os.fstat(fd)
    if st.st_uid != 0 or st.st_gid != gid or stat.S_IMODE(st.st_mode) != 0o750 or uid < 1000:
        os.close(fd)
        fail("unsafe_home_ownership")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        fail("file_busy")
    # Only create missing immediate children under the non-writable parent.
    # Never follow or change metadata of an existing child as root.
    for sub_name, sub_mode in ((("public_html", 0o750), (TRASH_DIR, 0o700)) if prepare else ()):
        created = False
        try:
            os.mkdir(sub_name, mode=0o700, dir_fd=fd)
            created = True
        except FileExistsError:
            pass
        child = os.open(sub_name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
        try:
            if created:
                os.fchmod(child, sub_mode)
                os.fchown(child, uid, gid)
            info = os.fstat(child)
            if info.st_uid not in (0, uid) or (sub_name == TRASH_DIR and (info.st_uid != uid or info.st_gid != gid or stat.S_IMODE(info.st_mode) != 0o700)):
                fail("unsafe_home_ownership")
        finally:
            os.close(child)
    DISPLAY_HOME = str(home)
    os.fchdir(fd)
    os.chroot(".")
    os.chdir("/")
    os.setgroups([])
    os.setgid(gid)
    os.setuid(uid)
    os.umask(0o022)
    # Retain this directory FD (inside the new root) until process exit so the
    # per-home flock remains held. No outside directory descriptors are opened.
    return pathlib.Path("/"), fd


def lock_active_account(account_id, lock_path="/run/lock/bluecloude-preview-sites.lock", db_path="/var/lib/hosting-panel/panel.sqlite3"):
    # Serialize suspension against in-flight file requests, including if the
    # API disconnects before the privileged worker has exited.
    fd = os.open(lock_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
            raise ValueError("unsafe hosting lifecycle lock")
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            fail("file_busy")
        path = pathlib.Path(db_path)
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("unsafe hosting database")
        with contextlib.closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
            row = db.execute("SELECT COALESCE(l.phase,'active') FROM hosting_accounts h LEFT JOIN hosting_account_lifecycle l ON l.user_id=h.user_id WHERE h.user_id=?", (account_id,)).fetchone()
        if row is None:
            fail("account_not_provisioned")
        if row[0] != "active":
            fail("account_suspended")
        return fd
    except BaseException:
        os.close(fd)
        raise


def main() -> None:
    if os.geteuid() != 0:
        sys.exit(1)
    raw_line = sys.stdin.buffer.readline(65536)
    if not raw_line.endswith(b"\n"):
        fail("invalid_request")
    req = json.loads(raw_line[:-1].decode("utf-8"))
    if not isinstance(req, dict):
        fail("invalid_request")

    account_id = req.get("account_id")
    action = req.get("action")
    disk_mb = req.get("disk_quota_mb", 0)
    inode_q = req.get("inode_quota", 0)
    if (
        not isinstance(account_id, int) or isinstance(account_id, bool)
        or account_id < 1 or account_id > 999999999
        or not isinstance(action, str)
        or not isinstance(disk_mb, int) or disk_mb < 0
        or not isinstance(inode_q, int) or inode_q < 0
    ):
        fail("invalid_request")

    lifecycle_lock_fd = lock_active_account(account_id)
    acct = f"bcacct-{account_id}"
    try:
        pw = pwd.getpwnam(acct)
    except KeyError:
        fail("account_not_provisioned")
    home = pathlib.Path(f"/home/{acct}")
    if not home.is_dir() or home.is_symlink():
        fail("account_not_provisioned")
    kernel_quota = False
    if action == "usage":
        # Read desired values from the authoritative DB, not the request.
        disk_mb, inode_q = _usage.read_storage_quotas(_usage.DEFAULT_DB, account_id)
        kernel_quota = _usage.verify_kernel_user_quota(home, account_id, disk_mb, inode_q)
    home, home_lock_fd = enter_account_home(home, pw.pw_uid, pw.pw_gid, prepare=action != "usage")

    if action == "usage":
        op_usage(home, kernel_quota)
    elif action == "list":
        op_list(home, req)
    elif action == "mkdir":
        op_mkdir(home, req, disk_mb, inode_q)
    elif action == "create":
        op_create(home, req, disk_mb, inode_q)
    elif action == "read":
        op_read(home, req)
    elif action == "write":
        op_upload_or_write(home, req, disk_mb, inode_q, is_write=True)
    elif action == "upload":
        op_upload_or_write(home, req, disk_mb, inode_q, is_write=False)
    elif action == "download":
        op_download(home, req)
    elif action == "chmod":
        op_chmod(home, req)
    elif action in ("rename", "move"):
        op_move(home, req)
    elif action == "copy":
        op_copy(home, req, disk_mb, inode_q)
    elif action == "trash":
        op_trash(home, req)
    elif action == "list_trash":
        op_list_trash(home)
    elif action == "restore_trash":
        op_restore_trash(home, req)
    elif action == "delete":
        op_delete(home, req)
    elif action == "compress":
        op_compress(home, req, disk_mb, inode_q)
    elif action == "extract":
        op_extract(home, req, disk_mb, inode_q)
    else:
        fail("invalid_action")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        print(f"home-files-request failed: {exc}", file=sys.stderr)
        respond({"status": "error", "error": "file_operation_failed"})
