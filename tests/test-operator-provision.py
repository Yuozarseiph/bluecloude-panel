#!/usr/bin/env python3
"""Exercise real provisioning orchestration on relocated temp paths, with stub services."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
COMMIT = 'a' * 40

@unittest.skipUnless(os.geteuid() == 0, 'root-owned permission fixture required; no host files are changed')
class Provision(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = pathlib.Path(self.temp.name)
        self.etc = self.base / 'etc/hosting-panel'
        self.release = self.base / 'opt/hosting-panel/releases/0.7.0'
        self.repo = self.base / 'repo/installer'
        self.mock = self.base / 'bin'
        for path in (self.etc, self.release/'build-manifest', self.repo, self.mock, self.base/'var/lib', self.base/'home'):
            path.mkdir(parents=True, mode=0o755)
            path.chmod(0o755)
        (self.release.parent.parent/'current').symlink_to(self.release)
        (self.release/'build-manifest/git-commit').write_text(COMMIT+'\n')
        self.marker = self.etc/'hosting-provision-commit'
        self.marker.write_text('old\n')
        self.env = dict(os.environ, PATH=str(self.mock)+':'+os.environ['PATH'], CALLS=str(self.base/'calls'), FAILURE='')
        self.calls = self.base/'calls'
        script = (ROOT/'installer/provision-hosting.sh').read_text()
        for path in ('/etc/hosting-panel','/opt/hosting-panel'):
            script = script.replace(path, str(self.base)+path)
        self.script = self.repo/'provision-hosting.sh'
        self.script.write_text(script)
        for name in ('install-cli-link','ensure-account-registry','provision-panel-domain','provision-nginx','provision-mariadb','provision-php-extensions','provision-php-preview','provision-phpmyadmin','install-site-worker'):
            (self.repo/(name+'.sh')).write_text('printf "%s\\n" "${0##*/}" >> "$CALLS"\n[[ ${0##*/} != "$FAILURE" ]] || exit 42\n')
        mock = self.mock/'systemctl'
        mock.write_text('#!/bin/sh\nprintf "systemctl %s\\n" "$1" >> "$CALLS"\n');mock.chmod(0o755)
    def run_provision(self, failure='', commit=COMMIT):
        return subprocess.run(['bash', str(self.script),commit], env=dict(self.env,FAILURE=failure),capture_output=True,text=True)
    def test_order_and_marker(self):
        r=self.run_provision();self.assertEqual(r.returncode,0,r.stderr)
        calls=self.calls.read_text().splitlines()
        self.assertLess(calls.index('provision-php-extensions.sh'),calls.index('provision-php-preview.sh'))
        self.assertLess(calls.index('provision-php-preview.sh'),calls.index('provision-phpmyadmin.sh'))
        self.assertEqual(calls.count('provision-phpmyadmin.sh'),1)
        self.assertLess(calls.index('ensure-account-registry.sh'),calls.index('install-site-worker.sh'))
        self.assertEqual(self.marker.read_text().strip(), COMMIT)
    def test_failed_step_stops_and_keeps_marker(self):
        r=self.run_provision('provision-phpmyadmin.sh');self.assertEqual(r.returncode,42,r.stderr)
        self.assertIn('FAIL: phpMyAdmin',r.stderr)
        self.assertNotIn('install-site-worker.sh',self.calls.read_text())
        self.assertEqual(self.marker.read_text().strip(),'old')
    def test_wrong_commit_no_provision(self):
        r=self.run_provision(commit='b'*40);self.assertNotEqual(r.returncode,0);self.assertFalse(self.calls.exists())
        self.assertEqual(self.marker.read_text().strip(),'old')
    def registry(self):
        script=(ROOT/'installer/ensure-account-registry.sh').read_text()
        for path in ('/var/lib','/home'):
            script=script.replace(path,str(self.base)+path)
        path=self.repo/'registry.sh';path.write_text(script)
        getent=self.mock/'getent';getent.write_text('#!/bin/sh\necho "root:x:0:0:root:/root:/bin/bash"\n');getent.chmod(0o755)
        return subprocess.run(['bash',str(path)],env=self.env,capture_output=True,text=True)
    def test_registry_creation_and_idempotence(self):
        for _ in range(2):
            r=self.registry();self.assertEqual(r.returncode,0,r.stderr)
        path=self.base/'var/lib/hosting-panel-homes';self.assertEqual(path.stat().st_mode&0o777,0o700)
    def test_registry_refuses_existing_home_or_symlink(self):
        (self.base/'home/bcacct-123').mkdir()
        self.assertNotEqual(self.registry().returncode,0)
        (self.base/'home/bcacct-123').rmdir()
        path=self.base/'var/lib/hosting-panel-homes';path.symlink_to(self.base/'home')
        self.assertNotEqual(self.registry().returncode,0);self.assertTrue(path.is_symlink())

if __name__=='__main__': unittest.main(verbosity=2)
