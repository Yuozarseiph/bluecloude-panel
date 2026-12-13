#!/usr/bin/env python3
"""Unit tests for PHP settings readback, cap clamping, and FPM config rendering."""
import importlib.util
import pathlib
import sqlite3
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("enable_account_php", ROOT / "installer" / "enable-account-php.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class PHPSettingsWorkerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.tmp.name) / "panel.sqlite3"
        with sqlite3.connect(self.db) as c:
            c.executescript("""
            CREATE TABLE hosting_accounts(user_id INTEGER PRIMARY KEY, memory_max_mb INTEGER, tasks_max INTEGER);
            CREATE TABLE hosting_account_php_settings(
                user_id INTEGER PRIMARY KEY, memory_limit_mb INTEGER, upload_max_filesize_mb INTEGER,
                post_max_size_mb INTEGER, max_execution_time INTEGER, pm_max_children INTEGER,
                display_errors INTEGER, updated_at INTEGER
            );
            INSERT INTO hosting_accounts VALUES (10, 256, 12), (11, 64, 6);
            INSERT INTO hosting_account_php_settings VALUES (10, 512, 40, 20, 60, 20, 1, 100);
            """)

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_and_cap_clamping(self):
        s10 = mod.read_php_settings(10, self.db)
        self.assertEqual(s10["memory_limit_mb"], 256)
        self.assertEqual(s10["pm_max_children"], 6)
        self.assertEqual(s10["post_max_size_mb"], 40)
        self.assertTrue(s10["display_errors"])

        s11 = mod.read_php_settings(11, self.db)
        self.assertEqual(s11["memory_limit_mb"], 64)
        self.assertEqual(s11["pm_max_children"], 3)
        self.assertFalse(s11["display_errors"])

    def test_render_fpm_config(self):
        s = mod.read_php_settings(10, self.db)
        cfg = mod.render_fpm_config("bcacct-10", pathlib.Path("/home/bcacct-10"), s)
        self.assertIn("pm.max_children = 6", cfg)
        self.assertIn("request_terminate_timeout = 65s", cfg)
        self.assertIn("php_admin_flag[display_errors] = on", cfg)
        self.assertIn("php_admin_value[memory_limit] = 256M", cfg)
        self.assertIn("php_admin_value[upload_max_filesize] = 40M", cfg)
        self.assertIn("php_admin_value[post_max_size] = 40M", cfg)
        self.assertIn("php_admin_value[mysqli.default_socket] = /run/mysqld/mysqld.sock", cfg)
        self.assertIn("php_admin_value[pdo_mysql.default_socket] = /run/mysqld/mysqld.sock", cfg)
        self.assertIn("php_admin_value[open_basedir] = /home/bcacct-10:/tmp", cfg)
        self.assertIn("clear_env = yes", cfg)
        self.assertIn("security.limit_extensions = .php", cfg)


if __name__ == "__main__":
    unittest.main()
