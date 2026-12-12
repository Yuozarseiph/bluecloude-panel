#!/usr/bin/env python3
import contextlib
import importlib.util
import io
import os
import pathlib
import sqlite3
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('operator_inventory',ROOT/'installer/operator-inventory.py')
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)

class Inventory(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.db=pathlib.Path(tmp.name)/'panel.sqlite3'
        with sqlite3.connect(self.db) as c:
            c.executescript("""CREATE TABLE users(id INTEGER,login_name TEXT,enabled INTEGER,password_hash TEXT);
            CREATE TABLE hosting_accounts(user_id INTEGER);
            CREATE TABLE hosting_account_lifecycle(user_id INTEGER,phase TEXT);
            INSERT INTO users VALUES (1,'admin',1,'SECRET_HASH'),(2,'example',1,'SECRET_HASH'),(3,'disabled',0,'SECRET_HASH');
            INSERT INTO hosting_accounts VALUES (2),(3);
            INSERT INTO hosting_account_lifecycle VALUES(3,'suspended');""")
        self.db.chmod(0o600)
        owner=patch.object(mod.pwd,'getpwnam',return_value=types.SimpleNamespace(pw_uid=os.geteuid()));owner.start();self.addCleanup(owner.stop)
    def test_inventory_contains_only_hosting_accounts_and_no_hash(self):
        out=io.StringIO();before=self.db.read_bytes()
        with contextlib.redirect_stdout(out): mod.account_inventory(self.db)
        self.assertIn('example',out.getvalue());self.assertIn('suspended',out.getvalue());self.assertNotIn('SECRET_HASH',out.getvalue());self.assertNotIn('admin',out.getvalue());self.assertEqual(self.db.read_bytes(),before)
    def test_rejects_wide_mode(self):
        self.db.chmod(0o644)
        with self.assertRaises(ValueError): mod.account_inventory(self.db)
    def test_rejects_symlink(self):
        link=self.db.parent/'link';link.symlink_to(self.db)
        with self.assertRaises(ValueError): mod.account_inventory(link)

if __name__=='__main__':unittest.main(verbosity=2)
