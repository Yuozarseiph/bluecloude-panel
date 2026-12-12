#!/usr/bin/env python3
"""Unit tests for installer/manage-backups.py archive validation."""
import importlib.util
import io
import json
import os
import stat
import tempfile
import subprocess
from unittest.mock import patch
import pathlib
import tarfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("manage_backups", ROOT / "installer" / "manage-backups.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class BackupValidationTest(unittest.TestCase):
    def test_valid_members(self):
        for name in ("manifest.json", "files/public_html/index.html", "databases/bc_1_wp.sql"):
            ti = tarfile.TarInfo(name)
            mod.validate_tar_member(ti)

    def test_rejects_traversal_and_symlinks(self):
        for bad in ("../evil", "/etc/passwd", "other/file.txt", "files/../secret"):
            with self.assertRaises(ValueError):
                mod.validate_tar_member(tarfile.TarInfo(bad))
        sym = tarfile.TarInfo("files/link")
        sym.type = tarfile.SYMTYPE
        with self.assertRaises(ValueError):
            mod.validate_tar_member(sym)

    def test_backup_id_regex(self):
        self.assertIsNotNone(mod.BACKUP_ID_RE.match("20261212-204500-deadbeef"))
        self.assertIsNone(mod.BACKUP_ID_RE.match("../20261212-204500-deadbeef"))

    def test_scheduled_unit_and_function(self):
        self.assertTrue(callable(mod.run_scheduled))
        self.assertTrue((ROOT / "installer" / "systemd" / "bluecloude-backup.timer").is_file())
        self.assertTrue((ROOT / "installer" / "systemd" / "bluecloude-backup.service").is_file())


    def test_duplicate_and_parent_conflict(self):
        for names in [('files/a', 'files/a'), ('files/a', 'files/a/b'), ('databases/bc_1_app.sql/other',), ('files/.logs/error',)]:
            with self.subTest(names=names), tempfile.TemporaryFile() as f:
                with tarfile.open(fileobj=f, mode='w:') as tf:
                    for name in names:
                        tf.addfile(tarfile.TarInfo(name))
                f.seek(0)
                with tarfile.open(fileobj=f, mode='r:') as tf, self.assertRaises(ValueError):
                    mod.archive_members(tf)

    def test_bounded_dump_real_child(self):
        original = subprocess.run
        def simulated_dump(cmd, **kwargs):
            # Run a real subprocess with the real RLIMIT_FSIZE preexec hook.
            return original(['/usr/bin/python3', '-c', 'import os; os.write(1, b"a" * 8192)'], **kwargs)
        with patch.object(mod.subprocess, 'run', side_effect=simulated_dump):
            with self.assertRaises(ValueError):
                mod.bounded_dump('bc_1_app', 1024)
            self.assertEqual(len(mod.bounded_dump('bc_1_app', 8192)), 8192)


@unittest.skipUnless(os.geteuid() == 0, 'root required for actual chroot and UID/GID drop')
class ConfinedBackupTest(unittest.TestCase):
    UID = 23456
    GID = 23456

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = pathlib.Path(tmp.name)
        self.home = self.base / 'home'
        self.home.mkdir()
        os.chown(self.home, 0, self.GID)
        self.home.chmod(0o750)
        self.public = self.home / 'public_html'
        self.public.mkdir()
        os.chown(self.public, self.UID, self.GID)
        self.public.chmod(0o750)
        self.index = self.public / 'index.php'
        self.index.write_bytes(b'original')
        os.chown(self.index, self.UID, self.GID)
        self.index.chmod(0o600)
        self.outside = self.base / 'outside'
        self.outside.mkdir()
        self.secret = self.outside / 'secret'
        self.secret.write_bytes(b'outside-secret')
        self.secret.chmod(0o600)
        self.bdir = self.base / 'backups'
        self.addCleanup(patch.stopall)
        patch.object(mod, 'BACKUP_BASE', self.bdir).start()
        patch.object(mod, 'verify_account_enabled', return_value=[]).start()
        patch.object(mod, 'account_home', return_value=(self.home, self.UID, self.GID)).start()

    def archive(self, data=b'new', path='files/public_html/index.php'):
        f = tempfile.TemporaryFile()
        self.addCleanup(f.close)
        with tarfile.open(fileobj=f, mode='w:gz') as tf:
            ti = tarfile.TarInfo(path)
            ti.size = len(data)
            ti.mode = 0o644
            tf.addfile(ti, io.BytesIO(data))
        f.seek(0)
        return f

    def test_actual_backup_skips_links_and_fifo(self):
        (self.public / 'link').symlink_to(self.outside, target_is_directory=True)
        os.mkfifo(self.public / 'fifo')
        with tempfile.TemporaryFile() as f:
            mod.isolated_home(self.home, self.UID, self.GID, f.fileno(), False)
            f.seek(0)
            with tarfile.open(fileobj=f, mode='r:') as tf:
                self.assertEqual(set(tf.getnames()), {'files/public_html', 'files/public_html/index.php'})
                self.assertEqual(tf.extractfile('files/public_html/index.php').read(), b'original')

    def test_actual_child_cannot_read_root_only_file(self):
        secret = self.public / 'root-private'
        secret.write_bytes(b'root-secret')
        secret.chmod(0o600)
        with tempfile.TemporaryFile() as f, self.assertRaisesRegex(ValueError, 'Confined home'):
            mod.isolated_home(self.home, self.UID, self.GID, f.fileno(), False)

    def test_directory_swap_between_stat_and_open_fails_closed(self):
        victim = self.public / 'victim'
        victim.mkdir()
        os.chown(victim, self.UID, self.GID)
        original_open = os.open
        def racing_open(path, flags, *args, **kwargs):
            fd = kwargs.get('dir_fd')
            if path == 'victim' and fd is not None:
                os.rename('victim', 'victim-old', src_dir_fd=fd, dst_dir_fd=fd)
                os.symlink(str(self.outside), 'victim', dir_fd=fd)
            return original_open(path, flags, *args, **kwargs)
        with tempfile.TemporaryFile() as f, patch.object(mod.os, 'open', side_effect=racing_open):
            with self.assertRaisesRegex(ValueError, 'Confined home'):
                mod.isolated_home(self.home, self.UID, self.GID, f.fileno(), False)
        self.assertTrue(victim.is_symlink())
        self.assertEqual(self.secret.read_bytes(), b'outside-secret')

    def test_restore_refuses_symlink_parent_and_leaf(self):
        (self.public / 'escape').symlink_to(self.outside, target_is_directory=True)
        (self.public / 'leaf').symlink_to(self.secret)
        for rel in ('files/public_html/escape/secret', 'files/public_html/leaf'):
            with self.subTest(rel=rel), self.assertRaisesRegex(ValueError, 'Confined home'):
                mod.isolated_home(self.home, self.UID, self.GID, self.archive(path=rel).fileno(), True)
        self.assertEqual(self.secret.read_bytes(), b'outside-secret')

    def test_restore_file_actual_tenant_ownership(self):
        mod.isolated_home(self.home, self.UID, self.GID, self.archive().fileno(), True)
        self.assertEqual(self.index.read_bytes(), b'new')
        info = self.index.stat()
        self.assertEqual((info.st_uid, info.st_gid), (self.UID, self.GID))
        self.assertEqual(stat.S_IMODE(info.st_mode), 0o644)
        self.assertEqual(self.home.stat().st_uid, 0)

    def test_restore_oldest_at_retention_limit_preserves_recovery(self):
        with patch.object(mod, 'time', wraps=mod.time) as clock:
            clock.time.side_effect = range(100, 106)
            backups = []
            for i in range(5):
                self.index.write_bytes(str(i).encode())
                backups.append(mod.create_backup(7))
            self.index.write_bytes(b'corrupted')
            result = mod.restore_backup(7, backups[0]['backup_id'])
        self.assertTrue(result['restored'])
        self.assertEqual(self.index.read_bytes(), b'0')
        items = mod.list_backups(7)
        self.assertEqual(len(items), 5)
        self.assertIn(backups[0]['backup_id'], {m['backup_id'] for m in items})
        newest = items[0]
        with tarfile.open(self.bdir / 'bcacct-7' / (newest['backup_id'] + '.tar.gz'), 'r:gz') as tf:
            self.assertEqual(tf.extractfile('files/public_html/index.php').read(), b'corrupted')

    def test_failed_restore_preserves_source_and_recovery(self):
        source = mod.create_backup(7)
        self.index.unlink()
        self.index.symlink_to(self.secret)
        with self.assertRaisesRegex(ValueError, 'Confined home'):
            mod.restore_backup(7, source['backup_id'])
        self.assertEqual(len(mod.list_backups(7)), 2)
        self.assertEqual(self.secret.read_bytes(), b'outside-secret')

    def test_database_restore_uses_restricted_client_and_cleans_user(self):
        name = 'bc_7_app'
        raw = b'SELECT 1;'
        with patch.object(mod, 'verify_account_enabled', return_value=[name]), patch.object(mod, 'bounded_dump', return_value=raw):
            source = mod.create_backup(7)
            def client(cmd, **kwargs):
                self.assertIn('--binary-mode', cmd)
                self.assertIn('--local-infile=0', cmd)
                self.assertIn('--protocol=socket', cmd)
                self.assertEqual(kwargs['input'], raw)
                self.assertEqual(cmd[-1], name)
                options = pathlib.Path(cmd[1].split('=', 1)[1])
                self.assertEqual(options.stat().st_mode & 0o777, 0o600)
                secret = next(line.split('=', 1)[1] for line in options.read_text().splitlines() if line.startswith('password='))
                self.assertNotIn(secret, ' '.join(cmd))
                return subprocess.CompletedProcess(cmd, 0)
            with patch.object(mod, 'run_sql') as sql, patch.object(mod.subprocess, 'run', side_effect=client):
                result = mod.restore_backup(7, source['backup_id'])
                self.assertEqual(result['databases_restored'], [name])
                self.assertIn('DROP USER IF EXISTS', sql.call_args_list[-1].args[0])

    def test_legacy_archive_retained_and_restore_denied(self):
        legacy = mod.create_backup(7)
        meta_path = self.bdir / 'bcacct-7' / (legacy['backup_id'] + '.json')
        meta = json.loads(meta_path.read_text())
        del meta['home_confinement']
        meta_path.write_text(json.dumps(meta))
        self.assertFalse(mod.list_backups(7)[0]['restore_eligible'])
        self.index.write_bytes(b'current')
        with self.assertRaises(SystemExit):
            mod.restore_backup(7, legacy['backup_id'])
        self.assertEqual(self.index.read_bytes(), b'current')
        for _ in range(6):
            mod.create_backup(7)
        items = mod.list_backups(7)
        self.assertEqual(sum(m['restore_eligible'] for m in items), 5)
        self.assertIn(legacy['backup_id'], {m['backup_id'] for m in items})

    def test_private_backup_path_and_account_lock(self):
        with mod.backup_lock(7):
            with self.assertRaises(BlockingIOError), mod.backup_lock(7):
                pass
        (self.bdir / 'bcacct-8').symlink_to(self.outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            mod.account_dir(8)
        self.assertEqual(self.secret.read_bytes(), b'outside-secret')


if __name__ == "__main__":
    unittest.main()
