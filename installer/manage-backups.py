#!/usr/bin/env python3
"""Create, list, restore, and delete per-account backups (.tar.gz + SHA-256 manifest)."""
import argparse
import fcntl
import hashlib
import io
import json
import os
import pathlib
import pwd
import re
import secrets
import sqlite3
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
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"Path traversal in archive: {member.name}")
    if name != "manifest.json" and not name.startswith("files/") and not name.startswith("databases/"):
        raise ValueError(f"Unexpected archive root: {member.name}")


def verify_account_enabled(account_id: int, db_path: pathlib.Path = DATABASE) -> list[str]:
    if not db_path.is_file() or db_path.is_symlink():
        die(f"Invalid SQLite database path: {db_path}")
    with sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        row = conn.execute(
            "SELECT u.enabled FROM hosting_accounts h JOIN users u ON u.id=h.user_id WHERE h.user_id=?",
            (account_id,),
        ).fetchone()
        if not row or not row[0]:
            die(f"Enabled hosting account {account_id} required.")
        has_db = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hosting_databases'").fetchone()
        if not has_db:
            return []
        return [
            r[0]
            for r in conn.execute(
                "SELECT db_name FROM hosting_databases WHERE user_id=? AND state='active' ORDER BY db_name",
                (account_id,),
            ).fetchall()
        ]


def account_dir(account_id: int) -> pathlib.Path:
    BACKUP_BASE.mkdir(mode=0o700, exist_ok=True)
    os.chmod(BACKUP_BASE, 0o700)
    d = BACKUP_BASE / f"bcacct-{account_id}"
    d.mkdir(mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def list_backups(account_id: int) -> list[dict]:
    d = BACKUP_BASE / f"bcacct-{account_id}"
    if not d.is_dir() or d.is_symlink():
        return []
    items = []
    for p in d.iterdir():
        if p.suffix == ".json" and not p.is_symlink() and BACKUP_ID_RE.match(p.stem):
            try:
                m = json.loads(p.read_text(encoding="utf-8"))
                if m.get("account_id") == account_id and m.get("backup_id") == p.stem:
                    items.append(m)
            except Exception:
                pass
    items.sort(key=lambda x: x.get("created_at", 0), reverse=True)
    return items


def run_sql(sql: str) -> None:
    res = subprocess.run(["mariadb", "--batch", "--skip-column-names"], input=sql, text=True, capture_output=True, check=False)
    if res.returncode != 0:
        die(f"MariaDB command failed: {res.stderr.strip() or res.stdout.strip()}")


def create_backup(account_id: int) -> dict:
    active_dbs = verify_account_enabled(account_id)
    acct_name = f"bcacct-{account_id}"
    home = pathlib.Path("/home") / acct_name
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
            if home.is_dir() and not home.is_symlink():
                for root, dirs, files in os.walk(home, followlinks=False):
                    dirs[:] = [dn for dn in sorted(dirs) if dn != ".logs" and not (pathlib.Path(root) / dn).is_symlink()]
                    rel_root = pathlib.Path(root).relative_to(home)
                    if str(rel_root) != ".":
                        ti = tarfile.TarInfo(f"files/{rel_root.as_posix()}")
                        ti.type = tarfile.DIRTYPE
                        ti.mode = 0o750
                        tf.addfile(ti)
                    for fn in sorted(files):
                        fp = pathlib.Path(root) / fn
                        if fp.is_symlink() or not fp.is_file():
                            continue
                        st = fp.lstat()
                        file_count += 1
                        total_bytes += st.st_size
                        if file_count > MAX_FILES or total_bytes > MAX_UNCOMPRESSED_BYTES:
                            die("Backup exceeds file count or 64 MiB uncompressed limit.")
                        rel = (rel_root / fn).as_posix() if str(rel_root) != "." else fn
                        ti = tarfile.TarInfo(f"files/{rel}")
                        ti.size = st.st_size
                        ti.mode = st.st_mode & 0o777
                        ti.mtime = int(st.st_mtime)
                        with fp.open("rb") as fobj:
                            tf.addfile(ti, fobj)

            for db_name in active_dbs:
                res = subprocess.run(
                    ["mariadb-dump", "--single-transaction", "--routines", "--triggers", "--no-tablespaces", "--quick", "--", db_name],
                    stdin=subprocess.DEVNULL, capture_output=True, timeout=45, check=False,
                )
                if res.returncode != 0:
                    die(f"Failed to dump database {db_name}: {res.stderr.decode('utf-8', 'replace').strip()}")
                total_bytes += len(res.stdout)
                if total_bytes > MAX_UNCOMPRESSED_BYTES:
                    die("Backup exceeds 64 MiB uncompressed limit.")
                ti = tarfile.TarInfo(f"databases/{db_name}.sql")
                ti.size = len(res.stdout)
                ti.mode = 0o600
                tf.addfile(ti, io.BytesIO(res.stdout))
                dumped_dbs.append(db_name)

            meta_raw = json.dumps({
                "backup_id": backup_id,
                "account_id": account_id,
                "created_at": created_at,
                "files_count": file_count,
                "databases": dumped_dbs,
            }).encode("utf-8")
            ti = tarfile.TarInfo("manifest.json")
            ti.size = len(meta_raw)
            ti.mode = 0o600
            tf.addfile(ti, io.BytesIO(meta_raw))

        digest = sha256_file(tar_tmp)
        size_bytes = tar_tmp.stat().st_size
        manifest = {
            "backup_id": backup_id,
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

    existing = list_backups(account_id)
    for old in existing[MAX_RETENTION:]:
        oid = old["backup_id"]
        for ext in (".tar.gz", ".json"):
            p = bdir / f"{oid}{ext}"
            if p.exists() and not p.is_symlink():
                p.unlink()
    return manifest


def restore_backup(account_id: int, backup_id: str) -> dict:
    if not BACKUP_ID_RE.match(backup_id):
        die("Invalid backup ID.")
    active_dbs = set(verify_account_enabled(account_id))
    bdir = account_dir(account_id)
    tar_path = bdir / f"{backup_id}.tar.gz"
    json_path = bdir / f"{backup_id}.json"
    if not tar_path.is_file() or not json_path.is_file():
        die("Backup not found.")
    manifest = json.loads(json_path.read_text(encoding="utf-8"))
    if manifest.get("account_id") != account_id or sha256_file(tar_path) != manifest.get("sha256"):
        die("Backup integrity check failed.")

    with tarfile.open(tar_path, "r:gz") as tf:
        members = tf.getmembers()
        total = 0
        if len(members) > MAX_FILES + 64:
            die("Archive exceeds member limit.")
        for m in members:
            validate_tar_member(m)
            total += m.size
            if total > MAX_UNCOMPRESSED_BYTES:
                die("Archive exceeds uncompressed limit.")

    # Pre-restore recovery snapshot before mutating files or databases.
    create_backup(account_id)

    acct_name = f"bcacct-{account_id}"
    pw = pwd.getpwnam(acct_name)
    home = pathlib.Path("/home") / acct_name
    files_restored = 0
    dbs_restored: list[str] = []

    with tarfile.open(tar_path, "r:gz") as tf:
        for m in tf.getmembers():
            if m.name.startswith("files/"):
                rel = m.name[len("files/"):].rstrip("/")
                if not rel:
                    continue
                dest = home / rel
                if m.isdir():
                    dest.mkdir(parents=True, exist_ok=True)
                    os.chown(dest, pw.pw_uid, pw.pw_gid)
                    os.chmod(dest, 0o750)
                elif m.isfile():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    fobj = tf.extractfile(m)
                    if fobj is not None:
                        data = fobj.read()
                        fd, tmpf = tempfile.mkstemp(prefix=".rst-", dir=dest.parent)
                        with os.fdopen(fd, "wb") as out:
                            out.write(data)
                        os.chown(tmpf, pw.pw_uid, pw.pw_gid)
                        os.chmod(tmpf, m.mode & 0o644 or 0o644)
                        os.replace(tmpf, dest)
                        files_restored += 1
            elif m.name.startswith("databases/") and m.name.endswith(".sql") and m.isfile():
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
                run_sql(
                    f"CREATE USER '{tmp_user}'@'localhost' IDENTIFIED BY '{tmp_pw}';\n"
                    f"GRANT ALL PRIVILEGES ON `{escaped_db}`.* TO '{tmp_user}'@'localhost';\n"
                    "FLUSH PRIVILEGES;\n"
                )
                try:
                    res = subprocess.run(
                        ["mariadb", "--batch", "--local-infile=0", "-u", tmp_user, f"-p{tmp_pw}", db_name],
                        input=raw_sql, capture_output=True, timeout=55, check=False,
                    )
                    if res.returncode != 0:
                        die(f"Database restore failed for {db_name}")
                    dbs_restored.append(db_name)
                finally:
                    run_sql(f"DROP USER IF EXISTS '{tmp_user}'@'localhost';\nFLUSH PRIVILEGES;\n")

    return {"restored": True, "backup_id": backup_id, "files_restored": files_restored, "databases_restored": dbs_restored}


def delete_backup(account_id: int, backup_id: str) -> dict:
    if not BACKUP_ID_RE.match(backup_id):
        die("Invalid backup ID.")
    bdir = BACKUP_BASE / f"bcacct-{account_id}"
    for ext in (".tar.gz", ".json"):
        p = bdir / f"{backup_id}{ext}"
        if p.exists() and not p.is_symlink():
            p.unlink()
    return {"deleted": True, "backup_id": backup_id}


def run_scheduled(db_path: pathlib.Path = DATABASE) -> dict:
    if not db_path.is_file() or db_path.is_symlink():
        return {"backed_up": [], "busy": [], "failed": []}
    with sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        has_lc = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hosting_account_lifecycle'").fetchone()
        lc_sql = " AND NOT EXISTS(SELECT 1 FROM hosting_account_lifecycle l WHERE l.user_id=h.user_id AND l.phase<>'active')" if has_lc else ""
        aids = [int(r[0]) for r in conn.execute("SELECT h.user_id FROM hosting_accounts h JOIN users u ON u.id=h.user_id WHERE u.enabled=1" + lc_sql + " ORDER BY h.user_id").fetchall()]
    report = {"backed_up": [], "busy": [], "failed": []}
    for aid in aids:
        fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                report["busy"].append(aid)
                continue
            try:
                create_backup(aid)
                report["backed_up"].append(aid)
            except (Exception, SystemExit) as exc:
                report["failed"].append({"account_id": aid, "error": str(exc)})
        finally:
            os.close(fd)
    return report


def main() -> int:
    if os.geteuid() != 0:
        die("Run as root.")
    parser = argparse.ArgumentParser(description="Manage per-account backups.")
    parser.add_argument("action", choices=("list", "create", "restore", "delete", "scheduled"))
    parser.add_argument("account_id", nargs="?", type=int, default=0)
    parser.add_argument("backup_id", nargs="?", default="")
    args = parser.parse_args()
    if args.action == "scheduled":
        rep = run_scheduled()
        print(json.dumps(rep))
        return 1 if rep["failed"] else 0
    if not 1 <= args.account_id <= 999999999:
        die("Invalid account ID.")
    if args.action == "list":
        print(json.dumps({"backups": list_backups(args.account_id)}))
    elif args.action == "create":
        print(json.dumps(create_backup(args.account_id)))
    elif args.action == "restore":
        print(json.dumps(restore_backup(args.account_id, args.backup_id)))
    elif args.action == "delete":
        print(json.dumps(delete_backup(args.account_id, args.backup_id)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
