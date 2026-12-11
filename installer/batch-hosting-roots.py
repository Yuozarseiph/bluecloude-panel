#!/usr/bin/env python3
"""Batch cutover and recovery for one staged hosting account."""
import argparse
import contextlib
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

SPEC = importlib.util.spec_from_file_location(
    "root_switch", Path(__file__).with_name("switch-hosting-root.py")
)
SWITCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SWITCH)
FILES = SWITCH.FILES


@contextlib.contextmanager
def locked():
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(SWITCH.HOME["LOCK"], flags), "rb") as lock:
        info = os.fstat(lock.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
            raise ValueError("unsafe hosting lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def paths():
    return SWITCH.DOCS / ".root-batch-pending", SWITCH.DOCS / ".root-batches"


def sync_directory(path):
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def durable_unlink(path):
    if os.path.lexists(path):
        path.unlink()
        sync_directory(path.parent)


def durable_exchange(first, second):
    FILES["exchange"](first, second)
    sync_directory(first.parent)
    sync_directory(second.parent)


def identity(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("unexpected rollback directory")
    return [info.st_dev, info.st_ino]


def finalize(guard, journal, name):
    journal.replace(journal.with_name(name))
    sync_directory(journal.parent)
    durable_unlink(guard)


def previous_route(entry):
    marker = Path(entry["marker"])
    if entry["previous_marker"] is None:
        durable_unlink(marker)
    else:
        SWITCH.atomic(marker, entry["previous_marker"].encode("ascii"))
    for path, content in entry["previous_config"]:
        SWITCH.atomic(Path(path), content.encode("ascii"))


def recover_locked(guard, journal):
    if not os.path.lexists(guard):
        if os.path.lexists(journal):
            raise ValueError("batch journal exists without its maintenance guard")
        return False
    FILES["require_path"](guard, False, 0o644)
    if not os.path.lexists(journal):
        # The guard is installed before the journal and cleared after commit.
        durable_unlink(guard)
        return False
    FILES["require_path"](journal.parent, True, 0o700)
    FILES["require_path"](journal, False, 0o600)
    transaction = json.loads(journal.read_bytes())
    for entry in reversed(transaction["entries"]):
        if entry["copy"]:
            legacy, copy = Path(entry["legacy"]), Path(entry["copy"])
            current = [identity(legacy), identity(copy)]
            before = [entry["legacy_identity"], entry["copy_identity"]]
            if current == before[::-1]:
                durable_exchange(legacy, copy)
            elif current != before:
                raise ValueError("rollback directory identity changed; retaining the maintenance guard")
        previous_route(entry)
    SWITCH.command("/usr/bin/systemctl", "restart", SWITCH.NGINX)
    for entry in transaction["entries"]:
        SWITCH.verify(entry["domain"], Path(entry["previous_root"]))
    finalize(guard, journal, "last-recovered.json")
    print("Interrupted batch recovered and previous routes verified.")
    return True


def recover():
    guard, state = paths()
    if not os.path.lexists(guard) and not os.path.lexists(state / "pending.json"):
        return
    try:
        with locked():
            recover_locked(guard, state / "pending.json")
    except BlockingIOError:
        # The operator or a worker still holds the lock. The timer retries.
        return


def prepare_entry(action, account, home, stage, plan, primary, roots, domain, markers, copies):
    if action == "activate":
        item = SWITCH.staged_site(plan, account, primary, roots, domain)
    else:
        item = SWITCH.rollback_site(plan, account, domain, roots)
    relative = item["root"]
    original = SWITCH.DOCS / domain
    marker = markers / domain
    value = f"{account['linux_name']} {relative}\n"
    old = None
    if os.path.lexists(marker):
        FILES["require_path"](marker, False, 0o644)
        old = marker.read_text(encoding="ascii")
    if (action == "activate" and old is not None) or (action == "rollback" and old != value):
        raise ValueError(f"{domain} is not in the expected initial route state")

    config = SWITCH.render(domain)
    for path, content in config:
        FILES["require_path"](path, False, 0o644)
        if path.read_bytes() != content:
            raise ValueError(f"unmanaged configuration for {domain}")
    original_revision = FILES["manifest"](original)["revision"]
    destination = SWITCH.home_destination(home, relative, allow_create=action == "activate")
    if action == "activate":
        if not os.path.lexists(destination):
            source = stage / domain
            if original_revision != item["revision"] or FILES["manifest"](source)["revision"] != original_revision:
                raise ValueError(f"restaging required for {domain}")
            # Keep the staged original available for retry or recovery.
            temporary = Path(tempfile.mkdtemp(prefix=".root-prepare-", dir=home))
            try:
                shutil.copytree(source, temporary / "site")
                SWITCH.STAGE["sync_tree"](temporary / "site")
                (temporary / "site").rename(destination)
                sync_directory(destination.parent)
                sync_directory(temporary)
            finally:
                shutil.rmtree(temporary)
        if FILES["manifest"](destination)["revision"] != original_revision:
            raise ValueError(f"candidate root differs for {domain}")
        copy = None
    else:
        copy = copies / domain
        revision = FILES["manifest"](destination)["revision"]
        shutil.copytree(destination, copy)
        if FILES["manifest"](copy)["revision"] != revision:
            raise ValueError(f"could not verify rollback content for {domain}")
        SWITCH.STAGE["sync_tree"](copy)

    return {
        "domain": domain, "marker": str(marker), "previous_marker": old,
        "new_marker": value if action == "activate" else None,
        "previous_config": [[str(path), content.decode("ascii")] for path, content in config],
        "previous_root": str(original if action == "activate" else destination),
        "new_root": str(destination if action == "activate" else original),
        "legacy": str(original), "copy": str(copy) if copy else None,
        "legacy_identity": identity(original), "copy_identity": identity(copy) if copy else None,
    }


def apply_entry(entry):
    marker = Path(entry["marker"])
    if entry["copy"]:
        durable_exchange(Path(entry["legacy"]), Path(entry["copy"]))
    if entry["new_marker"] is None:
        durable_unlink(marker)
    else:
        SWITCH.atomic(marker, entry["new_marker"].encode("ascii"))
    for path, content in SWITCH.render(entry["domain"]):
        SWITCH.atomic(path, content)


def batch(action, user_id, requested):
    account = SWITCH.HOME["provision"](user_id)
    home = Path(account["home"])
    stage = home / ".bluecloude-migration"
    FILES["require_path"](stage, True, 0o700)
    plan_file = stage / "journal.json"
    mode = stat.S_IMODE(plan_file.lstat().st_mode)
    if mode not in (0o600, 0o644):
        raise ValueError("unsafe staging journal mode")
    FILES["require_path"](plan_file, False, mode)
    plan = json.loads(plan_file.read_bytes())
    domains = requested or [item["domain"] for item in plan["sites"]]
    if not 1 <= len(domains) <= 100 or len(domains) != len(set(domains)) or not all(map(FILES["valid_domain"], domains)):
        raise ValueError("invalid or duplicate domain in batch")
    guard, state = paths()
    journal = state / "pending.json"

    with locked():
        state.mkdir(mode=0o700, exist_ok=True)
        FILES["require_path"](state, True, 0o700)
        recover_locked(guard, journal)
        if action == "activate":
            primary, roots = SWITCH.STAGE["load_layout"](user_id)
        else:
            primary, roots = None, SWITCH.owned_domains(user_id)
        markers = SWITCH.DOCS / ".active-roots"
        markers.mkdir(mode=0o755, exist_ok=True)
        FILES["require_path"](markers, True, 0o755)
        copies = Path(tempfile.mkdtemp(prefix="rollback-", dir=state)) if action == "rollback" else None
        try:
            entries = [prepare_entry(action, account, home, stage, plan, primary, roots,
                                     domain, markers, copies) for domain in domains]
            if copies:
                SWITCH.STAGE["sync_tree"](copies)
            if action == "activate":
                snapshots = home / ".bluecloude-backups"
                snapshots.mkdir(mode=0o700, exist_ok=True)
                FILES["require_path"](snapshots, True, 0o700)
                SWITCH.mount_account(home, account["linux_name"])
                if SWITCH.STAGE["load_layout"](user_id) != (primary, roots):
                    raise ValueError("confirmed layout changed while preparing the batch")
            SWITCH.atomic(guard, b"hosting root operation pending\n")
            SWITCH.atomic(journal, json.dumps({"entries": entries}).encode("ascii"), 0o600)
        except BaseException:
            if not os.path.lexists(journal):
                durable_unlink(guard)
                if copies:
                    shutil.rmtree(copies)
            raise
        try:
            for entry in entries:
                apply_entry(entry)
            SWITCH.command("/usr/bin/systemctl", "restart", SWITCH.NGINX)
            for entry in entries:
                SWITCH.verify(entry["domain"], Path(entry["new_root"]))
        except BaseException:
            recover_locked(guard, journal)
            raise
        finalize(guard, journal, "last-completed.json")
        print(f"Batch {action} verified for {len(entries)} sites.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("activate", "rollback", "recover"))
    parser.add_argument("account", nargs="?", type=int)
    parser.add_argument("domains", nargs="*")
    opts = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("root operator required")
    if opts.action == "recover":
        if opts.account is not None or opts.domains:
            parser.error("recover accepts no account or domains")
        recover()
    else:
        if opts.account is None or opts.account <= 0:
            parser.error("an account ID is required")
        batch(opts.action, opts.account, opts.domains)


if __name__ == "__main__":
    main()
