#!/usr/bin/env python3
"""Stage and verify a copy of legacy preview sites without changing their routes."""
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import sqlite3
import stat
import sys

HERE = Path(__file__).resolve().parent
HOME = runpy.run_path(str(HERE / "provision-hosting-home.py"))
FILES = runpy.run_path(str(HERE / "static-publish-request.py"))
DOCS = Path("/var/lib/bluecloude-preview-sites")
MANAGEMENT_NAME = Path("/etc/hosting-panel/panel-domain")
ROOT_COMPONENT = re.compile(r"[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?\Z")


def load_layout(user_id):
    database = HOME["DATABASE"]
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        db.execute("BEGIN")
        row = db.execute(
            "SELECT primary_domain, relative_roots FROM hosting_layouts l "
            "JOIN users u ON u.id=l.user_id WHERE l.user_id=? AND u.enabled=1", (user_id,)
        ).fetchone()
        domains = {item[0] for item in db.execute(
            "SELECT domain FROM hosting_site_owners WHERE user_id=?", (user_id,)
        )}
    if row is None:
        raise ValueError("confirmed layout required")
    primary, data = row
    roots = json.loads(data)
    if not isinstance(roots, dict) or set(roots) != domains or primary not in domains or len(domains) > 100:
        raise ValueError("saved layout differs from domain ownership")
    panel = MANAGEMENT_NAME.read_text(encoding="ascii").strip()
    if not FILES["valid_domain"](panel):
        raise ValueError("invalid management hostname")
    unique = set()
    for domain, root in roots.items():
        if not FILES["valid_domain"](domain) or domain == panel or domain.endswith("." + panel):
            raise ValueError("invalid or reserved domain")
        if not isinstance(root, str) or not root or len(root) > 253:
            raise ValueError("invalid relative document root")
        parts = root.split("/")
        if root in unique or (root != domain and (len(root) > 240 or len(parts) > 8
                or not all(ROOT_COMPONENT.fullmatch(part) for part in parts))):
            raise ValueError("invalid or duplicate document root")
        unique.add(root)
    if any("/".join(parts[:index]) in unique for root in unique
           for parts in (root.split("/"),) for index in range(1, len(parts))):
        raise ValueError("nested document roots")
    return primary, roots


def sync_tree(root):
    for directory, _, filenames in os.walk(root, topdown=False, followlinks=False):
        for name in filenames:
            fd = os.open(Path(directory) / name, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write_journal(stage, payload):
    pathname = stage / "journal.json"
    with pathname.open("x", encoding="ascii") as output:
        json.dump(payload, output, sort_keys=True)
        output.flush()
        os.fsync(output.fileno())
    fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def stage_layout(user_id):
    if os.geteuid() != 0:
        raise ValueError("root operator required")
    identity = HOME["provision"](user_id)
    home = Path(identity["home"])
    with os.fdopen(os.open(HOME["LOCK"], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as lock:
        info = os.fstat(lock.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
            raise ValueError("unsafe hosting lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        primary, roots = load_layout(user_id)
        FILES["require_path"](DOCS, True, 0o755)
        plans = []
        for domain, relative in sorted(roots.items()):
            destination = home / relative
            current = home
            for part in Path(relative).parts[:-1]:
                current /= part
                if os.path.lexists(current):
                    FILES["require_path"](current, True, 0o755)
            if os.path.lexists(destination):
                raise ValueError("existing document root collision")
            source = DOCS / domain
            revision = FILES["manifest"](source)["revision"]
            plans.append({"domain": domain, "root": relative, "revision": revision})
        stage = home / ".bluecloude-migration"
        stage.mkdir(mode=0o700)
        try:
            for item in plans:
                domain = item["domain"]
                source = DOCS / domain
                candidate = stage / domain
                shutil.copytree(source, candidate)
                if (FILES["manifest"](source)["revision"] != item["revision"]
                        or FILES["manifest"](candidate)["revision"] != item["revision"]):
                    raise ValueError("site content changed during staging")
                sync_tree(candidate)
            if load_layout(user_id) != (primary, roots):
                raise ValueError("saved layout changed during staging")
            journal = {"state": "staged", "account": identity, "primary_domain": primary, "sites": plans}
            write_journal(stage, journal)
            fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except BaseException:
            shutil.rmtree(stage)
            raise
        return stage


if __name__ == "__main__":
    if len(sys.argv) != 2 or not re.fullmatch(r"[1-9][0-9]{0,18}", sys.argv[1]):
        sys.exit("Usage: sudo python3 -I installer/stage-hosting-layout.py ACCOUNT_ID")
    try:
        print(stage_layout(int(sys.argv[1])))
    except (OSError, ValueError, KeyError, sqlite3.Error, FILES["Conflict"], FILES["Invalid"]) as err:
        sys.exit(f"Hosting migration staging failed: {err}")
