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
terminate=load('terminate-hosting-account')

class Lifecycle(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.base=pathlib.Path(temp.name);self.path=self.base/'panel.sqlite3'
        self.db=sqlite3.connect(self.path);self.addCleanup(self.db.close);self.path.chmod(0o600)
        self.db.execute('PRAGMA foreign_keys=ON')
        migrations=sorted((ROOT/'panel-api/internal/storage/migrations').glob('*.sql'))
        self.assertEqual(len(migrations),13)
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

    def test_v12_to_v13_termination_intent_guards(self):
        migrations=sorted((ROOT/'panel-api/internal/storage/migrations').glob('*.sql'))
        for path in migrations[10:12]:self.db.executescript(path.read_text())
        self.db.execute("INSERT INTO hosting_account_lifecycle(user_id,phase,revision,updated_at,db_sync_pending) VALUES(42,'suspended',4,2,0)")
        self.db.execute("UPDATE users SET enabled=0 WHERE id=42")
        self.db.commit()
        self.db.executescript(migrations[12].read_text())
        self.assertEqual(self.db.execute('SELECT phase,revision,termination_pending FROM hosting_account_lifecycle WHERE user_id=42').fetchone(),('suspended',4,0))
        with self.assertRaisesRegex(ValueError,'Durable termination intent'):
            terminate.verify_termination_db_state(42,self.path)
        self.db.execute('UPDATE hosting_account_lifecycle SET termination_pending=1 WHERE user_id=42')
        self.db.commit()
        for statement in ("UPDATE users SET enabled=1 WHERE id=42", "UPDATE hosting_account_lifecycle SET phase='resuming' WHERE user_id=42", "DELETE FROM hosting_account_lifecycle WHERE user_id=42"):
            with self.assertRaises(sqlite3.IntegrityError):self.db.execute(statement)
        with self.assertRaisesRegex(ValueError,'Remaining'):
            terminate.verify_termination_db_state(42,self.path)
        self.db.execute('DELETE FROM hosting_managed_domains WHERE user_id=42')
        self.db.execute('DELETE FROM hosting_site_owners WHERE user_id=42')
        self.db.commit()
        terminate.verify_termination_db_state(42,self.path)
        with self.assertRaises(sqlite3.IntegrityError):self.db.execute('DELETE FROM hosting_accounts WHERE user_id=42')
        self.db.execute('UPDATE hosting_account_lifecycle SET termination_pending=0 WHERE user_id=42')
        self.db.execute('DELETE FROM hosting_accounts WHERE user_id=42')
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        self.assertEqual(self.db.execute('PRAGMA integrity_check').fetchone(),('ok',))
        self.assertEqual(self.db.execute('SELECT enabled FROM users WHERE id=42').fetchone(),(0,))
        self.assertEqual(self.db.execute('SELECT count(*) FROM hosting_accounts WHERE user_id=43').fetchone(),(1,))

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

@unittest.skipUnless(os.geteuid()==0,'root required for private termination fixtures')
class TerminationBoundary(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.base=pathlib.Path(tmp.name)
        self.homes=self.base/'homes';self.homes.mkdir()
        self.registry=self.base/'registry';self.registry.mkdir(mode=0o700)
        self.home=self.homes/'bcacct-42'
        self.record=self.registry/'42.json'
        for name,value in [('HOMES',self.homes),('REGISTRY',self.registry),('BACKUP_BASE',self.base/'backups')]:
            p=patch.object(terminate,name,value);p.start();self.addCleanup(p.stop)
        from types import SimpleNamespace
        self.pw=SimpleNamespace(pw_name='bcacct-42',pw_uid=12345,pw_gid=12345,pw_dir=str(self.home),pw_shell='/usr/sbin/nologin',pw_gecos='BlueCloude managed account 42')
        self.group=SimpleNamespace(gr_name='bcacct-42',gr_gid=12345,gr_mem=[])
        self.p=patch.object(terminate.pwd,'getpwnam',return_value=self.pw).start()
        self.g=patch.object(terminate.grp,'getgrnam',return_value=self.group).start()
        patch.object(terminate.pwd,'getpwall',return_value=[self.pw]).start()
        patch.object(terminate.grp,'getgrall',return_value=[self.group]).start()
        self.addCleanup(patch.stopall)

    def reserve(self):
        self.record.write_text('{"user_id":42,"uid":12345,"gid":12345}');self.record.chmod(0o600)
        self.home.mkdir(mode=0o750);os.chown(self.home,0,12345)

    def test_foreign_same_name_or_changed_uid_refused(self):
        with self.assertRaisesRegex(ValueError,'Unmanaged'):terminate.verify_managed_identity(42)
        self.reserve()
        self.assertEqual(terminate.verify_managed_identity(42),(self.pw,self.group))
        self.pw.pw_uid=12346
        with self.assertRaisesRegex(ValueError,'differs'):terminate.verify_managed_identity(42)

    def test_partial_identity_removal_requires_home_absent(self):
        self.reserve()
        self.p.side_effect=KeyError
        with self.assertRaisesRegex(ValueError,'Home identity'):terminate.verify_managed_identity(42)
        self.home.rmdir()
        self.assertEqual(terminate.verify_managed_identity(42),(None,self.group))

    def test_same_device_bind_mount_refused(self):
        mountinfo=f'24 1 8:1 / {self.home}/nested rw - ext4 /dev/mock rw\n'
        with patch.object(pathlib.Path,'read_text',return_value=mountinfo):
            with self.assertRaisesRegex(ValueError,'Mounted path'):terminate.require_no_mounts(self.home)

    def test_backup_busy_and_unsafe_object_preserved(self):
        base=terminate.BACKUP_BASE;base.mkdir(mode=0o700)
        path=base/'bcacct-42';path.mkdir(mode=0o700)
        (path/'archive.tar.gz').touch(mode=0o600)
        lock=path/'.lock';lock.touch(mode=0o600)
        with lock.open('rb') as fd:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):terminate.remove_backup_dir(path)
        (path/'unexpected').symlink_to(self.base)
        with self.assertRaises(ValueError):terminate.remove_backup_dir(path)
        self.assertTrue((path/'archive.tar.gz').exists())
        (path/'unexpected').unlink();terminate.remove_backup_dir(path)
        self.assertFalse(path.exists())

if __name__=='__main__':unittest.main()
