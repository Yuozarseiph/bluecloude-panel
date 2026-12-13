#!/usr/bin/env python3
"""Live Ubuntu VM acceptance test for account disk and inode storage accounting."""
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
CHECK = ROOT / "installer" / "check-account-storage.py"
DISPOSABLE_ID = 999902


def run_json(cmd: list[str]) -> dict:
    res = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if res.returncode != 0:
        raise AssertionError(f"Command failed ({cmd}): {res.stderr}\n{res.stdout}")
    return json.loads(res.stdout)


def make_fixture_db(path: pathlib.Path, disk_mb: int, inode_quota: int) -> None:
    with sqlite3.connect(path) as db:
        db.executescript(
            """
            CREATE TABLE users (id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL);
            CREATE TABLE hosting_accounts (
                user_id INTEGER PRIMARY KEY,
                disk_quota_mb INTEGER NOT NULL,
                inode_quota INTEGER NOT NULL
            );
            """
        )
        db.execute("INSERT INTO users(id, enabled) VALUES (?, 1)", (DISPOSABLE_ID,))
        db.execute(
            "INSERT INTO hosting_accounts(user_id, disk_quota_mb, inode_quota) VALUES (?, ?, ?)",
            (DISPOSABLE_ID, disk_mb, inode_quota),
        )


def main() -> int:
    if os.geteuid() != 0:
        print("Run as root on the Ubuntu VM.", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix="bc-storage-live-") as tmp:
        tmp_path = pathlib.Path(tmp)
        db_path = tmp_path / "fixture.sqlite3"
        home_base = tmp_path / "homes"
        home_base.mkdir(mode=0o755)
        make_fixture_db(db_path, disk_mb=64, inode_quota=500)

        # Unprovisioned home reports provisioned=False honestly.
        out0 = run_json([sys.executable, "-I", str(CHECK), str(DISPOSABLE_ID), "--db", str(db_path), "--home-base", str(home_base)])
        assert out0["provisioned"] is False
        assert out0["disk_quota_bytes"] == 64 * 1024 * 1024
        assert out0["inode_quota"] == 500

        # Provision fixture home with regular files, a hardlink (deduped), and a symlink to /etc (never traversed).
        home = home_base / f"bcacct-{DISPOSABLE_ID}"
        pub = home / "public_html"
        pub.mkdir(parents=True)
        data_file = pub / "data.bin"
        data_file.write_bytes(b"x" * 16384)
        os.link(data_file, pub / "data-hardlink.bin")
        os.symlink("/etc", pub / "escape-link")

        out1 = run_json([sys.executable, "-I", str(CHECK), str(DISPOSABLE_ID), "--db", str(db_path), "--home-base", str(home_base)])
        assert out1["provisioned"] is True
        assert out1["logical_bytes"] == 16384, out1
        assert out1["allocated_bytes"] >= 16384, out1
        # Inodes: home dir (1) + public_html (1) + data.bin/hardlink shared inode (1) + symlink inode (1) = 4
        assert out1["inodes_used"] == 4, out1
        assert out1["over_disk_quota"] is False
        assert out1["over_inode_quota"] is False
        assert out1["kernel_quota_enforced"] is False
        assert isinstance(out1["filesystem_quota_option_present"], bool)
        print(
            f"PASS: account storage accounting verified (allocated={out1['allocated_bytes']}B, "
            f"logical={out1['logical_bytes']}B, inodes={out1['inodes_used']}, "
            f"kernel_quota_enforced={out1['kernel_quota_enforced']}). "
            "Synthetic temporary home; this does not establish quota status on the actual hosting filesystem."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
