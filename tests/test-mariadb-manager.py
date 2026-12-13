#!/usr/bin/env python3
"""Unit tests for installer/manage-mariadb.py helpers."""
import importlib.util
import io
import json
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


    def test_create_and_rotate_verify_socket_before_returning_credentials(self):
        password = 'SyntheticPassword1234567890123456'
        for action in ('create', 'rotate'):
            with self.subTest(action=action), patch.object(mod.os, 'geteuid', return_value=0), patch.object(mod.sys, 'argv', ['manage-mariadb.py', action, '7', 'app', '--skip-quota']), patch.object(mod.sys, 'stdout', io.StringIO()) as output, patch.object(mod, 'generate_password', return_value=password), patch.object(mod, 'run_sql') as sql, patch.object(mod, 'verify_credentials') as verify:
                self.assertEqual(mod.main(), 0)
                verify.assert_called_once_with('bc_7_app', password)
                self.assertEqual(json.loads(output.getvalue())['host'], 'localhost')
                self.assertIn("'bc_7_app'@'localhost'", sql.call_args.args[0])

    def test_socket_probe_uses_private_option_file_and_exact_identity(self):
        password = 'SyntheticPassword1234567890123456'
        def client(cmd, **kwargs):
            self.assertIn('--protocol=socket', cmd)
            self.assertIn('--socket=/run/mysqld/mysqld.sock', cmd)
            self.assertNotIn(password, ' '.join(cmd))
            options = pathlib.Path(cmd[1].split('=', 1)[1])
            self.assertEqual(options.stat().st_mode & 0o777, 0o600)
            self.assertIn('password=' + password, options.read_text())
            self.assertEqual(kwargs['input'], 'SELECT CURRENT_USER(), DATABASE();\n')
            return subprocess.CompletedProcess(cmd, 0, 'bc_7_app@localhost\tbc_7_app\n', '')
        with patch.object(mod.subprocess, 'run', side_effect=client):
            mod.verify_credentials('bc_7_app', password)
        with patch.object(mod.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'unexpected@localhost\tbc_7_app\n', '')), patch.object(mod.sys, 'stderr', io.StringIO()):
            with self.assertRaises(SystemExit):
                mod.verify_credentials('bc_7_app', password)

    def test_failed_credential_probe_never_emits_password(self):
        with patch.object(mod.os, 'geteuid', return_value=0), patch.object(mod.sys, 'argv', ['manage-mariadb.py', 'create', '7', 'app', '--skip-quota']), patch.object(mod.sys, 'stdout', io.StringIO()) as output, patch.object(mod, 'run_sql'), patch.object(mod, 'verify_credentials', side_effect=SystemExit(1)):
            with self.assertRaises(SystemExit):
                mod.main()
            self.assertEqual(output.getvalue(), '')

    def test_admin_client_uses_explicit_local_socket(self):
        with patch.object(mod.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '1\n', '')) as run:
            self.assertEqual(mod.run_sql('SELECT 1;'), '1\n')
            self.assertEqual(run.call_args.args[0][:5], ['mariadb', '--no-defaults', '--protocol=socket', '--socket=/run/mysqld/mysqld.sock', '--user=root'])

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

    def test_lock_and_unlock_account_issue_account_lock_and_kill_connections(self):
        with patch.object(mod.os, 'geteuid', return_value=0), patch.object(mod.sys, 'argv', ['manage-mariadb.py', 'lock_account', '7', '--db', '/nonexistent-test.db']), patch.object(mod.sys, 'stdout', io.StringIO()) as out, patch.object(mod, 'run_sql', side_effect=['bc_7_app\n', '', '42\n']) as sql, patch.object(mod.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')) as proc:
            self.assertEqual(mod.main(), 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload['locked_users'], ['bc_7_app'])
            self.assertEqual(payload['killed_connections'], 1)
            self.assertIn("ALTER USER IF EXISTS 'bc_7_app'@'localhost' ACCOUNT LOCK;", sql.call_args_list[1].args[0])
            self.assertIn('KILL CONNECTION 42;', proc.call_args.kwargs['input'])
        with patch.object(mod.os, 'geteuid', return_value=0), patch.object(mod.sys, 'argv', ['manage-mariadb.py', 'unlock_account', '7', '--db', '/nonexistent-test.db']), patch.object(mod.sys, 'stdout', io.StringIO()) as out, patch.object(mod, 'run_sql', side_effect=['bc_7_app\n', '']) as sql:
            self.assertEqual(mod.main(), 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload['unlocked_users'], ['bc_7_app'])
            self.assertIn("ALTER USER IF EXISTS 'bc_7_app'@'127.0.0.1' ACCOUNT UNLOCK;", sql.call_args_list[1].args[0])


if __name__ == "__main__":
    unittest.main()
