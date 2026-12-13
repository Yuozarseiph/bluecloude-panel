#!/usr/bin/env python3
"""Unit tests for phpMyAdmin provisioner and home-files-request.py quota helpers."""
import pathlib
import importlib.util
import os
import tempfile
from unittest.mock import patch
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


spec = importlib.util.spec_from_file_location('storage_scan', ROOT / 'installer/check-account-storage.py')
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)


class StorageAccountingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name) / 'home'
        self.root.mkdir()
        self.outside = pathlib.Path(tmp.name) / 'outside'
        self.outside.mkdir()
        (self.outside / 'secret').write_bytes(b'x' * 1234)

    def test_hardlink_and_symlink_accounting(self):
        (self.root / 'file').write_bytes(b'x' * 64)
        os.link(self.root / 'file', self.root / 'link')
        (self.root / 'escape').symlink_to(self.outside, target_is_directory=True)
        self.assertEqual(scan.measure_tree(self.root)[1:], (64, 3))
        self.assertEqual(scan.measure_tree(self.root, deduplicate=False)[1:], (128, 4))

    def test_directory_swap_fails_closed(self):
        (self.root / 'victim').mkdir()
        original = scan.os.open
        def swap(path, flags, *args, **kwargs):
            if path == 'victim':
                (self.root / 'victim').rename(self.root / 'renamed')
                (self.root / 'victim').symlink_to(self.outside, target_is_directory=True)
            return original(path, flags, *args, **kwargs)
        with patch.object(scan.os, 'open', side_effect=swap):
            with self.assertRaises((OSError, ValueError)):
                scan.measure_tree(self.root)

    def test_scan_error_not_partial_success(self):
        with patch.object(scan.os, 'scandir', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                scan.measure_tree(self.root)

    def test_scan_entry_limit(self):
        (self.root / 'file').touch()
        with patch.object(scan, 'MAX_SCAN_ENTRIES', 1):
            with self.assertRaisesRegex(ValueError, 'entry limit'):
                scan.measure_tree(self.root)


class KernelQuotaReadbackTest(unittest.TestCase):
    def test_exact_limits_only(self):
        from types import SimpleNamespace
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            home=pathlib.Path(tmp)/'bcacct-42';home.mkdir()
            pw=SimpleNamespace(pw_uid=12345,pw_gid=home.stat().st_gid,pw_dir=str(home),pw_gecos='BlueCloude managed account 42')
            quota=scan.QuotaRecord();quota.valid=5
            quota.bhard=quota.bsoft=64*1024;quota.ihard=quota.isoft=500
            mount=subprocess.CompletedProcess([],0,'/home rw,usrquota\n','')
            active=subprocess.CompletedProcess([],0,'user quota on /home is on\n','')
            with patch.object(scan.pathlib.Path,'lstat',return_value=SimpleNamespace(st_mode=0o40750,st_uid=0,st_gid=pw.pw_gid)),patch.object(scan.pwd,'getpwnam',return_value=pw),patch.object(scan.subprocess,'run',side_effect=[mount,active]*4),patch.object(scan,'kernel_quota_record',return_value=quota):
                self.assertTrue(scan.verify_kernel_user_quota(home,42,64,500))
                quota.ihard=499
                self.assertFalse(scan.verify_kernel_user_quota(home,42,64,500))
                quota.ihard=500;quota.bsoft=0
                self.assertFalse(scan.verify_kernel_user_quota(home,42,64,500))
                quota.bsoft=64*1024;quota.valid=1
                self.assertFalse(scan.verify_kernel_user_quota(home,42,64,500))
            with patch.object(scan.pathlib.Path,'lstat',return_value=SimpleNamespace(st_mode=0o40750,st_uid=0,st_gid=pw.pw_gid)),patch.object(scan.pwd,'getpwnam',return_value=pw),patch.object(scan.subprocess,'run',side_effect=[mount,subprocess.CompletedProcess([],0,'user quota on /home is off\n','')]),patch.object(scan,'kernel_quota_record') as read:
                self.assertFalse(scan.verify_kernel_user_quota(home,42,64,500));read.assert_not_called()


class PMAAndQuotaFilesTest(unittest.TestCase):
    def test_phpmyadmin_files_exist(self):
        self.assertTrue((ROOT / "installer" / "provision-phpmyadmin.sh").is_file())
        self.assertTrue((ROOT / "installer" / "systemd" / "bluecloude-phpmyadmin.service").is_file())
        txt = (ROOT / "installer" / "provision-phpmyadmin.sh").read_text(encoding="utf-8")
        self.assertIn("AllowRoot'] = false", txt)
        self.assertIn("127.0.0.1:8445", txt)
        self.assertIn("['host'] = 'localhost'", txt)
        self.assertIn("['socket'] = '/run/mysqld/mysqld.sock'", txt)


if __name__ == "__main__":
    unittest.main()
