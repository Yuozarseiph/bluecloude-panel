#!/usr/bin/env python3
"""Exercise real Linux identity and home isolation with disposable accounts."""
import importlib.util
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location(
    "provision_home", Path(__file__).resolve().parents[1] / "installer/provision-hosting-home.py"
)
PROVISION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROVISION)
STAGE_SPEC = importlib.util.spec_from_file_location(
    "stage_home", Path(__file__).resolve().parents[1] / "installer/stage-hosting-layout.py"
)
STAGE = importlib.util.module_from_spec(STAGE_SPEC)
STAGE_SPEC.loader.exec_module(STAGE)
ROUTE_SPEC = importlib.util.spec_from_file_location("route_fixture", Path(__file__).with_name("hosting_route_fixture.py"))
ROUTE = importlib.util.module_from_spec(ROUTE_SPEC)
ROUTE_SPEC.loader.exec_module(ROUTE)
SWITCH_SPEC = importlib.util.spec_from_file_location(
    "switch_root", Path(__file__).resolve().parents[1] / "installer/switch-hosting-root.py"
)
SWITCH = importlib.util.module_from_spec(SWITCH_SPEC)
SWITCH_SPEC.loader.exec_module(SWITCH)





class HostingHomeTests(unittest.TestCase):
    def test_isolated_homes_and_collision(self):
        self.assertEqual(os.geteuid(), 0, "Run this disposable Linux integration test as root")
        with tempfile.TemporaryDirectory(prefix="bluecloude-home-qa-", dir="/run") as directory:
            base = Path(directory)
            base.chmod(0o711)
            PROVISION.HOMES = base / "homes"
            PROVISION.HOMES.mkdir(mode=0o755)
            PROVISION.REGISTRY = base / "registry"
            PROVISION.LOCK = base / "lock"
            PROVISION.LOCK.touch(mode=0o644)
            PROVISION.DATABASE = base / "qa.sqlite3"
            first = 100000000000000 + secrets.randbelow(900000000000000)
            ids = [first, first + 1, first + 2]
            names = [f"bcacct-{i}" for i in ids]
            for name in names:
                self.assertIsNone(PROVISION.lookup(name))
                self.assertFalse(PROVISION.group_exists(name))
            with sqlite3.connect(PROVISION.DATABASE) as db:
                db.executescript(
                    "CREATE TABLE users(id INTEGER PRIMARY KEY, enabled INTEGER);"
                    "CREATE TABLE hosting_accounts(user_id INTEGER PRIMARY KEY);"
                    "CREATE TABLE hosting_site_owners(domain TEXT PRIMARY KEY, user_id INTEGER);"
                    "CREATE TABLE hosting_layouts(user_id INTEGER PRIMARY KEY, primary_domain TEXT, relative_roots TEXT);"
                )
                db.executemany("INSERT INTO users VALUES (?,1)", [(i,) for i in ids])
                db.executemany("INSERT INTO hosting_accounts VALUES (?)", [(i,) for i in ids])
            PROVISION.DATABASE.chmod(0o600)
            try:
                a = PROVISION.provision(ids[0])
                b = PROVISION.provision(ids[1])
                self.assertNotEqual(a["uid"], b["uid"])
                self.assertEqual(a, PROVISION.provision(ids[0]))
                private = Path(a["home"]) / "synthetic.txt"
                private.write_text("synthetic QA content", encoding="ascii")
                private.chmod(0o644)
                for name, file, expected in ((names[0], private, 0), (names[1], private, 1)):
                    result = subprocess.run(
                        ["/usr/sbin/runuser", "-u", name, "--", "/usr/bin/test", "-r", str(file)],
                        check=False,
                    )
                    self.assertEqual(result.returncode, expected)
                STAGE.HOME.update(provision=PROVISION.provision, DATABASE=PROVISION.DATABASE, LOCK=PROVISION.LOCK)
                STAGE.DOCS = base / "legacy"
                STAGE.DOCS.mkdir(mode=0o755)
                STAGE.MANAGEMENT_NAME = base / "management-name"
                STAGE.MANAGEMENT_NAME.write_text("panel.test", encoding="ascii")
                source = STAGE.DOCS / "example.test"
                source.mkdir(mode=0o755)
                (source / "index.html").write_text("<p>fixture</p>", encoding="ascii")
                (source / "index.html").chmod(0o644)
                (source / ".env").write_text("KEY=synthetic", encoding="ascii")
                (source / ".env").chmod(0o600)
                peer_site = STAGE.DOCS / "second.test"
                peer_site.mkdir(mode=0o755)
                (peer_site / "index.html").write_text("<p>other site</p>", encoding="ascii")
                (peer_site / "index.html").chmod(0o644)
                roots = {"example.test": "apps/web/public", "second.test": "second.test"}
                with sqlite3.connect(PROVISION.DATABASE) as db:
                    db.executemany("INSERT INTO hosting_site_owners VALUES (?,?)",
                                   [(domain, ids[0]) for domain in roots])
                    db.execute("INSERT INTO hosting_layouts VALUES (?,'example.test',?)",
                               (ids[0], json.dumps(roots)))
                stage = STAGE.stage_layout(ids[0])
                journal = json.loads((stage / "journal.json").read_text())
                self.assertEqual(len(journal["sites"]), 2)
                self.assertEqual(SWITCH.staged_site(journal, a, "example.test", roots, None)["domain"], "example.test")
                peer = SWITCH.staged_site(journal, a, "example.test", roots, "second.test")
                self.assertEqual(peer["revision"], STAGE.FILES["manifest"](peer_site)["revision"])
                self.assertEqual(SWITCH.rollback_site(journal, a, "second.test", set(roots)), peer)
                with self.assertRaisesRegex(ValueError, "no longer belongs"):
                    SWITCH.rollback_site(journal, a, "second.test", {"example.test"})
                with self.assertRaisesRegex(ValueError, "absent from"):
                    SWITCH.staged_site(journal, a, "example.test", roots, "outside.test")
                with self.assertRaisesRegex(ValueError, "changed since staging"):
                    SWITCH.staged_site(journal, a, "example.test", {"example.test": "changed"}, None)
                self.assertEqual((stage / "example.test/.env").stat().st_mode & 0o777, 0o600)
                self.assertEqual((stage / "example.test/index.html").read_bytes(),
                                 (source / "index.html").read_bytes())
                self.assertFalse((Path(a["home"]) / roots["example.test"]).exists())
                with self.assertRaises(FileExistsError):
                    STAGE.stage_layout(ids[0])
                home = Path(a["home"])
                (home / "linked").symlink_to(base)
                with self.assertRaises(SWITCH.FILES["Conflict"]):
                    SWITCH.home_destination(home, "linked/escape", allow_create=True)
                destination = SWITCH.home_destination(home, roots["example.test"], allow_create=True)
                ROUTE.exercise_route_change(base, a, source, stage, STAGE.FILES, destination)
                self.assertEqual(STAGE.FILES["manifest"](stage / "second.test")["revision"], peer["revision"])
                self.assertEqual(STAGE.FILES["manifest"](peer_site)["revision"], peer["revision"])
                (PROVISION.HOMES / names[2]).symlink_to(base)
                with self.assertRaisesRegex(ValueError, "unmanaged Linux identity or home collision"):
                    PROVISION.provision(ids[2])
                self.assertIsNone(PROVISION.lookup(names[2]))
            finally:
                for user_id, name in zip(ids[:2], names[:2]):
                    account = PROVISION.lookup(name)
                    if account and account.pw_dir == str(PROVISION.HOMES / name) and (
                        account.pw_gecos == f"BlueCloude managed account {user_id}"
                    ):
                        subprocess.run(["/usr/sbin/userdel", "--", name], check=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
