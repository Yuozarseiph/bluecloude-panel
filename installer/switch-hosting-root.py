#!/usr/bin/env python3
"""Switch or restore one confirmed, staged preview document root."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
STAGE = runpy.run_path(str(HERE / "stage-hosting-layout.py"))
FILES = STAGE["FILES"]
HOME = STAGE["HOME"]
DOCS = FILES["DOCS"]
BASE = FILES["BASE"]
NGINX = "bluecloude-preview-nginx.service"


def command(*args):
    return subprocess.check_output(args, text=True, timeout=30).strip()


def atomic(path, content, mode=0o644):
    fd, temporary = tempfile.mkstemp(prefix=".root-switch-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def exact_or_install(target, content):
    if os.path.lexists(target):
        FILES["require_path"](target, False, 0o644)
        if target.read_bytes() != content:
            raise ValueError(f"unmanaged configuration at {target}")
    else:
        atomic(target, content)


def render(domain):
    script = """set -euo pipefail
source "$1"
id=$(preview_php_registered "$2" "$3/preview-php-enabled")
if [[ $4 == http ]]; then
    preview_site_config "$2" "$5" 8080 "$id"
else
    preview_tls_site_config "$2" "$5" 8444 "$3/preview-tls" "$id"
fi
"""
    return [
        (BASE / folder / f"{domain}.conf", subprocess.check_output(
            ["/usr/bin/bash", "-c", script, "bash",
             str(HERE.parent / "panel-agent/drivers/nginx/preview-config.sh"),
             domain, str(BASE), protocol, str(DOCS)], timeout=15
        )) for folder, protocol in (("preview-sites", "http"), ("preview-tls-conf", "https"))
    ]


def verify(domain, path):
    last_error = None
    for _ in range(10):
        try:
            FILES["verify"](domain, path)
            break
        except (OSError, FILES["Conflict"], subprocess.SubprocessError) as err:
            last_error = err
            time.sleep(0.3)
    else:
        raise ValueError("web verification failed") from last_error

    marker = BASE / "preview-php-enabled" / domain
    if marker.is_file():
        for protocol, port in (("http", 8080), ("https", 8444)):
            args = ["/usr/bin/curl", "--noproxy", "*", "-fsS", "--max-time", "5",
                    "--resolve", f"{domain}:{port}:127.0.0.1"]
            if protocol == "https":
                args += ["--cacert", str(BASE / "preview-tls" / domain / "cert.pem")]
            info = json.loads(command(*args, f"{protocol}://{domain}:{port}/runtime.php"))
            if (info["domain"] != domain or info["sapi"] != "fpm-fcgi" or info["uid"] <= 0
                    or info["panel_access"] or info["peer_access"]):
                raise ValueError("PHP-FPM isolation verification failed")


def mount_account(home, identity):
    aliases = DOCS / ".account-homes"
    aliases.mkdir(mode=0o755, exist_ok=True)
    FILES["require_path"](aliases, True, 0o755)
    mount = aliases / identity
    mount.mkdir(mode=0o755, exist_ok=True)
    initial = mount.lstat()
    original = home.stat()
    if not stat.S_ISDIR(initial.st_mode) or initial.st_uid != 0:
        raise ValueError("unsafe account mount target")
    already_mounted = subprocess.run(
        ["/usr/bin/mountpoint", "-q", str(mount)], check=False
    ).returncode == 0
    if already_mounted:
        if (initial.st_ino, initial.st_dev) != (original.st_ino, original.st_dev):
            raise ValueError("mount target belongs to another filesystem object")
    elif (stat.S_IMODE(initial.st_mode) != 0o755 or initial.st_gid != 0 or any(mount.iterdir())):
        raise ValueError("account mount target contains unmanaged data")
    name = command("/usr/bin/systemd-escape", "--path", "--suffix=mount", str(mount))
    units = Path("/etc/systemd/system")
    spec = f"[Unit]\nDescription=BlueCloude managed home {identity}\n\n[Mount]\nWhat={home}\nWhere={mount}\nType=none\nOptions=bind\n\n[Install]\nWantedBy=local-fs.target\n"
    exact_or_install(units / name, spec.encode("ascii"))
    for unit in (NGINX, "bluecloude-static-publish@.service"):
        directory = units / f"{unit}.d"
        directory.mkdir(mode=0o755, exist_ok=True)
        FILES["require_path"](directory, True, 0o755)
        setting = f"[Unit]\nRequiresMountsFor={mount}\n"
        if unit == NGINX:
            setting += f"\n[Service]\nSupplementaryGroups={identity}\n"
        exact_or_install(directory / f"60-home-{identity}.conf", setting.encode("ascii"))
    command("/usr/bin/systemctl", "daemon-reload")
    command("/usr/bin/systemctl", "enable", "--now", name)
    original, bound = home.stat(), mount.stat()
    if (original.st_ino, original.st_dev) != (bound.st_ino, bound.st_dev):
        raise ValueError("mounted home does not match the confirmed account")


def staged_site(journal, identity, primary, roots, requested_domain):
    sites = journal.get("sites", [])
    if (journal.get("state") != "staged" or journal.get("account") != identity
            or journal.get("primary_domain") != primary or not 1 <= len(sites) <= 100):
        raise ValueError("the staging journal does not match the confirmed account layout")
    if len(roots) != len(sites) or {item["domain"]: item["root"] for item in sites} != roots:
        raise ValueError("desired layout changed since staging")
    domain = requested_domain or primary
    for item in sites:
        if item["domain"] == domain:
            return item
    raise ValueError("domain is absent from the confirmed staging journal")


def rollback_site(journal, identity, requested_domain, owned_domains):
    if journal.get("state") != "staged" or journal.get("account") != identity:
        raise ValueError("the staging journal does not match the confirmed account")
    domain = requested_domain or journal["primary_domain"]
    if domain not in owned_domains:
        raise ValueError("site no longer belongs to the staged account")
    for item in journal["sites"]:
        if item["domain"] == domain:
            return item
    raise ValueError("domain is absent from the confirmed staging journal")


def owned_domains(user_id):
    database = HOME["DATABASE"]
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        return {row[0] for row in db.execute(
            "SELECT domain FROM hosting_site_owners WHERE user_id=?", (user_id,)
        )}


def home_destination(home, relative, allow_create):
    parent = home
    parts = relative.split("/")
    filesystem = home.lstat().st_dev
    for component in parts[:-1]:
        parent /= component
        if not os.path.lexists(parent) and allow_create:
            parent.mkdir(mode=0o755)
            parent.chmod(0o755)
        info = FILES["require_path"](parent, True, 0o755)
        if info.st_dev != filesystem or subprocess.run(
            ["/usr/bin/mountpoint", "-q", str(parent)], check=False
        ).returncode == 0:
            raise ValueError("document-root parent crosses a filesystem boundary")
    return parent / parts[-1]


def switch(action, user_id, requested_domain=None):
    identity = HOME["provision"](user_id)
    home = Path(identity["home"])
    stage = home / ".bluecloude-migration"
    FILES["require_path"](stage, True, 0o700)
    journal_path = stage / "journal.json"
    journal_mode = stat.S_IMODE(journal_path.lstat().st_mode)
    if journal_mode not in (0o600, 0o644):
        raise ValueError("unsafe staging journal mode")
    FILES["require_path"](journal_path, False, journal_mode)
    journal = json.loads((stage / "journal.json").read_text())
    with os.fdopen(os.open(HOME["LOCK"], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as lock:
        info = os.fstat(lock.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
            raise ValueError("unsafe hosting lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if os.path.lexists(DOCS / ".root-batch-pending"):
            raise ValueError("batch document-root recovery is pending")
        if action == "activate":
            primary, roots = STAGE["load_layout"](user_id)
            item = staged_site(journal, identity, primary, roots, requested_domain)
        else:
            item = rollback_site(journal, identity, requested_domain, owned_domains(user_id))
        domain, relative = item["domain"], item["root"]
        original = DOCS / domain
        markers = DOCS / ".active-roots"
        markers.mkdir(mode=0o755, exist_ok=True)
        FILES["require_path"](markers, True, 0o755)
        marker = markers / domain
        digest = hashlib.sha256(domain.encode("ascii")).hexdigest()
        state = stage / ("switch.json" if domain == journal["primary_domain"] else f"switch-{digest}.json")
        expected_marker = f"{identity['linux_name']} {relative}\n".encode("ascii")
        last_rollback = None
        if os.path.lexists(state):
            FILES["require_path"](state, False, 0o600)
            previous_state = json.loads(state.read_bytes())
            if previous_state["state"] not in ("active", "rolled_back"):
                raise ValueError("interrupted route change requires journal review")
            last_rollback = previous_state.get("rollback_copy")
        if action == "activate" and os.path.lexists(marker):
            raise ValueError("site already has an active account root")
        if action == "rollback":
            FILES["require_path"](marker, False, 0o644)
            if marker.read_bytes() != expected_marker:
                raise ValueError("active mapping differs from the confirmed layout")
        previous = render(domain)
        for path, content in previous:
            FILES["require_path"](path, False, 0o644)
            if path.read_bytes() != content:
                raise ValueError("live config differs from the managed template")

        destination = home_destination(home, relative, allow_create=action == "activate")
        prepared = None
        if action == "activate":
            source_revision = FILES["manifest"](original)["revision"]
            if not os.path.lexists(destination):
                source = stage / domain
                if source_revision != item["revision"] or FILES["manifest"](source)["revision"] != source_revision:
                    raise ValueError("restage the site because content has changed")
                source.rename(destination)
            if FILES["manifest"](destination)["revision"] != source_revision:
                raise ValueError("account root and current site revisions differ")
            snapshots = home / ".bluecloude-backups"
            snapshots.mkdir(mode=0o700, exist_ok=True)
            FILES["require_path"](snapshots, True, 0o700)
            mount_account(home, identity["linux_name"])
        else:
            FILES["manifest"](original)
            revision = FILES["manifest"](destination)["revision"]
            prepared = Path(tempfile.mkdtemp(prefix=".home-rollback-", dir=FILES["BACKUPS"]))
            candidate = prepared / "source"
            shutil.copytree(destination, candidate)
            if FILES["manifest"](candidate)["revision"] != revision:
                raise ValueError("rollback copy verification failed")
            STAGE["sync_tree"](candidate)

        atomic(state, json.dumps({"state": action + "_pending", "domain": domain,
                                  "rollback_copy": str(prepared) if prepared else last_rollback}).encode(), 0o600)
        exchanged = False
        try:
            if action == "activate":
                atomic(marker, expected_marker)
            else:
                FILES["exchange"](candidate, original)
                exchanged = True
                marker.unlink()
            for path, content in render(domain):
                atomic(path, content)
            command("/usr/bin/systemctl", "restart", NGINX)
            verify(domain, destination if action == "activate" else original)
        except BaseException:
            if exchanged:
                FILES["exchange"](candidate, original)
            if action == "activate":
                marker.unlink(missing_ok=True)
            else:
                atomic(marker, expected_marker)
            for path, content in previous:
                atomic(path, content)
            command("/usr/bin/systemctl", "restart", NGINX)
            verify(domain, original if action == "activate" else destination)
            atomic(state, json.dumps({"state": "rolled_back" if action == "activate" else "active",
                                      "domain": domain, "rollback_copy": last_rollback}).encode(), 0o600)
            raise
        atomic(state, json.dumps({"state": "active" if action == "activate" else "rolled_back",
                                  "domain": domain, "rollback_copy": str(prepared) if prepared else last_rollback}).encode(), 0o600)
        print(f"{action} verified for {domain}")


if __name__ == "__main__":
    if (os.geteuid() != 0 or len(sys.argv) not in (3, 4) or sys.argv[1] not in ("activate", "rollback")
            or not re.fullmatch(r"[1-9][0-9]{0,18}", sys.argv[2])
            or (len(sys.argv) == 4 and not FILES["valid_domain"](sys.argv[3]))):
        sys.exit("Usage: sudo python3 -I installer/switch-hosting-root.py activate|rollback ACCOUNT_ID [DOMAIN]")
    try:
        switch(sys.argv[1], int(sys.argv[2]), sys.argv[3] if len(sys.argv) == 4 else None)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, FILES["Conflict"], FILES["Invalid"]) as err:
        sys.exit(f"Document-root switch failed: {err}")
