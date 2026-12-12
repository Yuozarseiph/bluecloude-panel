#!/usr/bin/env python3
"""Offline regression tests for updater cleanup and isolated Python imports.
No deployment, root access, installed services or network are needed.
"""
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
UPDATE = (ROOT / 'installer/update.sh').read_text()
TLS = (ROOT / 'installer/provision-preview-tls.sh').read_text()


class UpdateCleanup(unittest.TestCase):
    def test_isolated_helper_import_does_not_write_bytecode(self):
        # Import the real helper without executing main or touching live state.
        with tempfile.TemporaryDirectory() as directory:
            folder = pathlib.Path(directory)
            for name in ('managed-domain-request.py', 'enable-account-php.py'):
                shutil.copyfile(ROOT / 'installer' / name, folder / name)
            for source in (UPDATE, TLS):
                commands = [line for line in source.splitlines()
                            if 'python3 ' in line and ('managed-domain-request.py' in line or
                                                       'enable-account-php.py' in line)]
                self.assertTrue(commands)
                for command in commands:
                    self.assertIn('python3 -I -B ', command)
            subprocess.run([sys.executable, '-I', '-B', '-c',
                            'import runpy,sys; runpy.run_path(sys.argv[1])',
                            str(folder / 'managed-domain-request.py')], check=True)
            self.assertFalse(list(folder.rglob('*.pyc')))
            self.assertFalse(list(folder.rglob('__pycache__')))

    def test_exit_traps_preserve_status(self):
        # Exercise the actual cleanup function and both EXIT traps with a
        # deterministic rm failure, not a real privileged filesystem mutation.
        cleanup = re.search(r'^cleanup_work\(\)\{\n.*?^\}', UPDATE, re.M | re.S)
        self.assertIsNotNone(cleanup)
        traps = re.findall(r"^trap '([^']*cleanup_work[^']*)' EXIT$", UPDATE, re.M)
        self.assertEqual(len(traps), 2)
        for trap in traps:
            for rm_fails in (False, True):
                for status in (0, 7):
                    with self.subTest(trap=trap, rm_fails=rm_fails, status=status):
                        script = '\n'.join([
                            'set -Eeuo pipefail', 'work=/tmp/test-updater-cleanup',
                            'restore_paused(){ echo restored >&2; }',
                            f'rm(){{ return {int(rm_fails)}; }}', cleanup.group(),
                            f"trap '{trap}' EXIT", f'exit {status}',
                        ])
                        result = subprocess.run(['bash', '-c', script],
                                                capture_output=True, text=True)
                        self.assertEqual(result.returncode, status)
                        self.assertEqual('WARNING: temporary files remain' in result.stderr, rm_fails)
                        self.assertEqual('restored' in result.stderr,
                                         status != 0 and 'restore_paused' in trap)


if __name__ == '__main__':
    unittest.main(verbosity=2)
