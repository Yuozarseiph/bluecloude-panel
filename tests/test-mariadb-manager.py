#!/usr/bin/env python3
"""Unit tests for installer/manage-mariadb.py helpers."""
import importlib.util
import io
import subprocess
from unittest.mock import patch, Mock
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


    def test_import_disables_client_commands_and_hides_password(self):
        password = 'TestPassword123456789012345678901'
        raw = b'SELECT 1;'
        def client(cmd, **kwargs):
            self.assertIn('--binary-mode', cmd)
            self.assertIn('--local-infile=0', cmd)
            self.assertIn('--protocol=socket', cmd)
            self.assertEqual(kwargs['input'], raw)
            self.assertNotIn(password, ' '.join(cmd))
            options = pathlib.Path(cmd[1].split('=', 1)[1])
            self.assertEqual(options.stat().st_mode & 0o777, 0o600)
            self.assertIn('password=' + password, options.read_text())
            self.assertEqual(kwargs['stdout'], subprocess.DEVNULL)
            return subprocess.CompletedProcess(cmd, 0)
        with patch.object(mod.os, 'geteuid', return_value=0), patch.object(mod.sys, 'argv', ['manage-mariadb.py', 'import', '7', 'app']), patch.object(mod.sys, 'stdin', Mock(buffer=io.BytesIO(raw))), patch.object(mod.sys, 'stdout', io.StringIO()), patch.object(mod, 'generate_password', return_value=password), patch.object(mod, 'run_sql') as sql, patch.object(mod.subprocess, 'run', side_effect=client):
            self.assertEqual(mod.main(), 0)
            self.assertIn('DROP USER IF EXISTS', sql.call_args_list[-1].args[0])

    def test_partial_grant_failure_still_cleans_temporary_user(self):
        with patch.object(mod.os, 'geteuid', return_value=0), patch.object(mod.sys, 'argv', ['manage-mariadb.py', 'import', '7', 'app']), patch.object(mod.sys, 'stdin', Mock(buffer=io.BytesIO(b'SELECT 1;'))), patch.object(mod, 'run_sql', side_effect=[SystemExit(1), None]) as sql, patch.object(mod.subprocess, 'run') as client:
            with self.assertRaises(SystemExit):
                mod.main()
            self.assertIn('DROP USER IF EXISTS', sql.call_args_list[-1].args[0])
            client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
