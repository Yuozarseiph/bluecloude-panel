#!/usr/bin/env python3
"""Unit tests for installer/manage-backups.py archive validation."""
import importlib.util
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


if __name__ == "__main__":
    unittest.main()
