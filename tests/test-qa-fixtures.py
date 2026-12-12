#!/usr/bin/env python3
"""Exercise the collision guard without touching the actual system."""
import importlib.util
import pathlib
import sqlite3
import subprocess
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('guard', pathlib.Path(__file__).with_name('check-qa-fixtures.py'))
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class FixtureGuard(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE users(id INTEGER PRIMARY KEY)')
        self.connect = patch.object(guard.sqlite3, 'connect', return_value=self.db).start()
        self.addCleanup(patch.stopall)
        patch.object(guard.pwd, 'getpwnam', side_effect=KeyError).start()
        self.lexists = patch.object(guard.os.path, 'lexists', return_value=False).start()
        self.run = patch.object(guard.subprocess, 'run', side_effect=self.command).start()
        self.slice_state = 'not-found'
        self.sql_result = ''

    def command(self, args, **kwargs):
        return subprocess.CompletedProcess(args, 0, self.slice_state if args[0].endswith('systemctl') else self.sql_result, '')

    def test_available(self):
        for kind in guard.FIXTURES:
            guard.check(kind)

    def test_panel_collision(self):
        self.db.execute('INSERT INTO users VALUES (999901)')
        with self.assertRaises(ValueError):
            guard.check('limits')
        self.run.assert_not_called()

    def test_filesystem_collision(self):
        self.lexists.return_value = True
        with self.assertRaises(ValueError):
            guard.check('limits')
        self.run.assert_not_called()

    def test_slice_collision(self):
        self.slice_state = 'loaded'
        with self.assertRaises(ValueError):
            guard.check('limits')

    def test_database_collision(self):
        self.sql_result = 'bc_999903_bak'
        with self.assertRaises(ValueError):
            guard.check('recovery')

    def test_database_command_error(self):
        self.run.side_effect = subprocess.CalledProcessError(1, 'systemctl')
        with self.assertRaises(subprocess.SubprocessError):
            guard.check('limits')


if __name__ == '__main__':
    unittest.main(verbosity=2)
