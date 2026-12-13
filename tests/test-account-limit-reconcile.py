#!/usr/bin/env python3
"""Unit tests for installer/reconcile-account-limits.py (no root, no systemd)."""
import importlib.util
import pathlib
import sqlite3
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("reconcile", ROOT / "installer" / "reconcile-account-limits.py")
rec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rec)


class FakeApplier:
    def __init__(self, synced):
        self.synced = synced

    def slice_name(self, aid):
        return f"bluecloude-acct-{aid}.slice"

    def verify_slice_config(self, unit, cpu, mem, tasks):
        if unit not in self.synced:
            raise SystemExit(1)


class ReconcileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.tmp.name) / "panel.sqlite3"
        with sqlite3.connect(self.db) as c:
            c.executescript("""
            CREATE TABLE users(id INTEGER PRIMARY KEY, enabled INTEGER);
            CREATE TABLE hosting_accounts(user_id INTEGER PRIMARY KEY, cpu_quota_percent INTEGER, memory_max_mb INTEGER, tasks_max INTEGER);
            CREATE TABLE hosting_account_lifecycle(user_id INTEGER PRIMARY KEY, phase TEXT);
            INSERT INTO users VALUES (1,1),(2,1),(3,0),(4,1),(5,1);
            INSERT INTO hosting_accounts VALUES (1,100,512,64),(2,50,256,32),(3,100,512,64),(4,100,512,64),(5,100,512,64);
            INSERT INTO hosting_account_lifecycle VALUES (4,'suspended'),(5,'active');
            """)

    def tearDown(self):
        self.tmp.cleanup()

    def test_selects_only_enabled_active_accounts(self):
        self.assertEqual([a[0] for a in rec.active_accounts(self.db)], [1, 2, 5])

    def test_reapplies_only_drifted_and_reports_failures(self):
        calls = []

        def apply_cmd(aid):
            calls.append(aid)
            return subprocess.CompletedProcess([], 1 if aid == 5 else 0, "", "ERROR: Kernel pids.max mismatch")

        report = rec.reconcile(self.db, FakeApplier({"bluecloude-acct-1.slice"}), apply_cmd)
        self.assertEqual(calls, [2, 5])
        self.assertEqual(report["checked"], 3)
        self.assertEqual(report["in_sync"], [1])
        self.assertEqual(report["reapplied"], [2])
        self.assertEqual(report["failed"][0]["account_id"], 5)
        self.assertIn("pids.max", report["failed"][0]["error"])

    def test_quota_drift_reapplied_and_unavailable_reported(self):
        calls = []
        applier = FakeApplier({f"bluecloude-acct-{i}.slice" for i in (1, 2, 5)})
        states = {1: "verified", 2: "drift", 5: "unavailable"}
        applier.filesystem_quota_state = lambda db, aid: states[aid]
        def apply(aid):
            calls.append(aid)
            states[aid] = "verified"
            return subprocess.CompletedProcess([], 0, "", "")
        report = rec.reconcile(self.db, applier, apply)
        self.assertEqual(calls, [2])
        self.assertEqual(report["reapplied"], [2])
        self.assertEqual(report["quota_unverified"], [5])
        states[2] = "drift"
        report = rec.reconcile(self.db, applier, lambda aid: subprocess.CompletedProcess([], 0, "", ""))
        self.assertEqual(report["failed"][0]["account_id"], 2)

    def test_pre_lifecycle_schema(self):
        with sqlite3.connect(self.db) as c:
            c.execute("DROP TABLE hosting_account_lifecycle")
        self.assertEqual([a[0] for a in rec.active_accounts(self.db)], [1, 2, 4, 5])

    def test_skips_concurrently_disabled_account(self):
        import contextlib
        calls = []

        @contextlib.contextmanager
        def disable_during_lock():
            with sqlite3.connect(self.db) as c:
                c.execute("UPDATE users SET enabled=0 WHERE id=2")
            yield

        def apply_cmd(aid):
            calls.append(aid)
            return subprocess.CompletedProcess([], 0, "", "")

        report = rec.reconcile(self.db, FakeApplier({"bluecloude-acct-1.slice", "bluecloude-acct-5.slice"}), apply_cmd, lock_fn=disable_during_lock)
        self.assertEqual(calls, [])
        self.assertEqual(report["failed"], [])
        self.assertEqual(report["reapplied"], [])


if __name__ == "__main__":
    unittest.main()
