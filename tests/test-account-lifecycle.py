#!/usr/bin/env python3
"""Disposable SQLite migration and privileged-worker authorization tests."""
import fcntl
import importlib.util
import os
import pathlib
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parents[1]

def load(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'installer'/f'{name}.py')
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod

managed=load('managed-domain-request')
home=load('provision-hosting-home')
limits=load('apply-account-limits')
files=load('home-files-request')

class Lifecycle(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.base=pathlib.Path(temp.name);self.path=self.base/'panel.sqlite3'
        self.db=sqlite3.connect(self.path);self.addCleanup(self.db.close);self.path.chmod(0o600)
        self.db.execute('PRAGMA foreign_keys=ON')
        migrations=sorted((ROOT/'panel-api/internal/storage/migrations').glob('*.sql'))
        self.assertEqual(len(migrations),10)
        for path in migrations[:9]:self.db.executescript(path.read_text())
        for i in (42,43):
            self.db.execute("INSERT INTO users(id,login_name,password_hash,role,enabled,created_at,updated_at) VALUES(?,?,'hash','user',1,1,1)",(i,f'tenant-{i}'))
            self.db.execute('INSERT INTO hosting_accounts(user_id,max_sites,updated_at) VALUES(?,4,1)',(i,))
        for name,owner,primary in [('native.test',42,1),('sibling.test',42,0),('peer.test',43,1)]:
            self.db.execute('INSERT INTO hosting_site_owners VALUES(?,?,1)',(name,owner))
            self.db.execute("INSERT INTO hosting_managed_domains VALUES(?,?,?,?,'php',0,'apply',1,'active',1)",(name,owner,name,primary))
        self.db.commit()
        self.before=self.db.execute('SELECT * FROM hosting_managed_domains ORDER BY domain').fetchall()
        self.db.executescript(migrations[9].read_text())
        self.lock=self.base/'hosting.lock';self.lock.touch(mode=0o644)

    def suspend(self):
        self.db.execute("INSERT INTO hosting_account_lifecycle VALUES(42,'suspending',1,2)")
        self.db.execute("INSERT INTO hosting_account_resume_domains VALUES('native.test',42)")
        self.db.execute('UPDATE users SET enabled=0 WHERE id=42')
        self.db.execute("UPDATE hosting_managed_domains SET suspended=1,state='pending',generation=2 WHERE domain='native.test'")
        self.db.commit()

    def test_migration_preserves_existing_routes_and_owner_guard(self):
        self.assertEqual(self.db.execute('SELECT * FROM hosting_managed_domains ORDER BY domain').fetchall(),self.before)
        self.assertEqual(self.db.execute('PRAGMA integrity_check').fetchone(),('ok',))
        self.suspend()
        with self.assertRaises(sqlite3.IntegrityError):self.db.execute("INSERT INTO hosting_account_resume_domains VALUES('peer.test',42)")
        with self.assertRaises(sqlite3.IntegrityError):self.db.execute('UPDATE users SET enabled=1 WHERE id=42')
        with self.assertRaises(sqlite3.IntegrityError):self.db.execute("UPDATE users SET role='admin' WHERE id=42")
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_resume_worker_only_accepts_snapshot_pending_generation(self):
        self.suspend()
        with patch.object(managed.php,'DATABASE',self.path),patch.object(home,'DATABASE',self.path):
            self.assertTrue(managed.desired_from_db('native.test',2)[0]['suspended'])
            self.assertFalse(home.enabled_account(42,True))
            with self.assertRaises(SystemExit):limits.read_account_limits(self.path,42,True)
            self.db.execute("UPDATE hosting_account_lifecycle SET phase='resuming' WHERE user_id=42")
            self.db.execute("UPDATE hosting_managed_domains SET suspended=0,state='pending',generation=3 WHERE domain='native.test'")
            self.db.execute("UPDATE hosting_managed_domains SET state='pending',generation=3 WHERE domain='sibling.test'")
            self.db.commit()
            self.assertFalse(managed.desired_from_db('native.test',3)[0]['suspended'])
            with self.assertRaises(ValueError):managed.desired_from_db('native.test',2)
            with self.assertRaises(ValueError):managed.desired_from_db('sibling.test',3)
            self.assertTrue(home.enabled_account(42,True));self.assertFalse(home.enabled_account(42))
            self.assertEqual(limits.read_account_limits(self.path,42,True),(50,128,32))
            with self.assertRaises(SystemExit):limits.read_account_limits(self.path,42)

    @unittest.skipUnless(os.geteuid()==0,'root required for root-owned lock fixture')
    def test_home_worker_lock_and_phase(self):
        with patch.object(files,'fail',side_effect=lambda code: (_ for _ in ()).throw(ValueError(code))):
            fd=files.lock_active_account(42,self.lock,self.path)
            try:
                with self.lock.open('rb') as other:
                    with self.assertRaises(BlockingIOError):fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)
            finally:os.close(fd)
            with self.lock.open('rb') as other:
                fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with self.assertRaisesRegex(ValueError,'file_busy'):files.lock_active_account(42,self.lock,self.path)
            self.suspend()
            with self.assertRaisesRegex(ValueError,'account_suspended'):files.lock_active_account(42,self.lock,self.path)
            os.close(files.lock_active_account(43,self.lock,self.path))

if __name__=='__main__':unittest.main()
