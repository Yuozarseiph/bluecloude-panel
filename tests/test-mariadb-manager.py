#!/usr/bin/env python3
"""Unit tests for installer/manage-mariadb.py helpers."""
import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("manage_mariadb", ROOT / "installer" / "manage-mariadb.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class MariaDBManagerTest(unittest.TestCase):
    def test_generate_password(self):
        p = mod.generate_password()
        self.assertEqual(len(p), 32)
        self.assertTrue(p.isalnum())

    def test_parse_sizes_output(self):
        out = "bc_79_app\t16384\nmysql\t999\nbc_12_wp\t0\n"
        self.assertEqual(mod.parse_sizes_output(out), {"bc_79_app": 16384, "bc_12_wp": 0})

    def test_import_cap_constant(self):
        self.assertEqual(mod.MAX_EXPORT_BYTES, 16 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
