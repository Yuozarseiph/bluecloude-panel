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

@unittest.skipUnless(os.geteuid() == 0, 'root-owned fixtures only; no host files are changed')
class DeploymentProfile(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = pathlib.Path(self.temp.name)
        self.etc = self.base / 'etc'
        self.etc.mkdir(mode=0o755)
        self.etc.chmod(0o755)
        self.marker = self.etc / 'deployment-profile'
        self.helper = ROOT / 'installer/deployment-profile.sh'

    def run_helper(self, operation):
        return subprocess.run(['bash', '-c', 'set -Eeuo pipefail; source "$1"; '+operation,
                               'profile-test', str(self.helper), str(self.marker)],
                              capture_output=True, text=True)

    def test_create_and_refuse_conversion(self):
        self.assertEqual(self.run_helper('bluecloude_profile "$2"').stdout, 'legacy\n')
        r=self.run_helper('bluecloude_write_profile server "$2"'); self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(self.run_helper('bluecloude_profile "$2"').stdout,'server\n')
        self.assertEqual(self.marker.stat().st_mode & 0o777, 0o644)
        self.assertNotEqual(self.run_helper('bluecloude_write_profile development "$2"').returncode,0)
        self.assertEqual(self.marker.read_text(),'server\n')

    def test_refuse_malformed_and_unsafe_marker(self):
        for value in ('server', 'server\n\n', ' server\n', 'unknown\n'):
            self.marker.write_text(value); self.marker.chmod(0o644)
            self.assertNotEqual(self.run_helper('bluecloude_profile "$2"').returncode,0)
        self.marker.write_text('server\n'); self.marker.chmod(0o666)
        self.assertNotEqual(self.run_helper('bluecloude_profile "$2"').returncode,0)
        self.marker.chmod(0o644)
        other=self.etc/'other'; other.hardlink_to(self.marker)
        self.assertNotEqual(self.run_helper('bluecloude_profile "$2"').returncode,0)
        other.unlink(); self.marker.rename(other); self.marker.symlink_to(other)
        self.assertNotEqual(self.run_helper('bluecloude_profile "$2"').returncode,0)

    def test_development_marker(self):
        r=self.run_helper('bluecloude_write_profile development "$2"'); self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(self.run_helper('bluecloude_profile "$2"').stdout,'development\n')

    def test_preflight_active_quota_and_failure(self):
        # Execute the real readiness script and existing quota detector on relocated paths.
        repo=self.base/'repo'; inst=repo/'installer'; inst.mkdir(parents=True)
        shutil.copyfile(ROOT/'installer/apply-account-limits.py',inst/'apply-account-limits.py')
        fake=self.base/'bin'; fake.mkdir()
        home=self.base/'home'; home.mkdir()
        controllers=self.base/'controllers'; controllers.write_text('cpu memory pids io\n')
        osrelease=self.base/'os-release'; osrelease.write_text('ID=ubuntu\nVERSION_ID=24.04\n')
        kernel=self.base/'osrelease'; kernel.write_text('6.8.0-generic\n')
        systemd=self.base/'systemd'; systemd.mkdir()
        script=(ROOT/'installer/server-preflight.sh').read_text()
        for old,new in (('/etc/os-release',osrelease),('/run/systemd/system',systemd),('/proc/sys/kernel/osrelease',kernel),('/sys/fs/cgroup/cgroup.controllers',controllers),('/usr/bin/findmnt',fake/'findmnt'),("'/home'",f"'{home}'")):
            script=script.replace(old,str(new))
        path=inst/'server-preflight.sh'; path.write_text(script)
        for name, body in {
            'findmnt': '#!/bin/sh\ncase "$2" in TARGET,SOURCE,FSTYPE,OPTIONS) echo "/home /dev/fake ext4 rw,usrquota";; *) echo "/home rw,usrquota";; esac\n',
            'quotaon': '#!/bin/sh\necho "user quota on /home (/dev/fake) is ${QUOTA_STATE:-off}"\n',
            'setquota': '#!/bin/sh\nexit 99\n',
        }.items():
            tool=fake/name; tool.write_text(body); tool.chmod(0o755)
        env=dict(os.environ,PATH=str(fake)+':'+os.environ['PATH'])
        def run(state): return subprocess.run(['bash',str(path)],env=dict(env,QUOTA_STATE=state),capture_output=True,text=True)
        self.assertNotEqual(run('off').returncode,0)
        r=run('on'); self.assertEqual(r.returncode,0,r.stdout+r.stderr); self.assertIn('active user quota reported',r.stdout)
        kernel.write_text('6.8.0-microsoft-standard-WSL2\n')
        self.assertNotEqual(run('on').returncode,0)
        kernel.write_text('6.8.0-generic\n'); controllers.write_text('cpu memory pids\n')
        self.assertNotEqual(run('on').returncode,0)

    def test_empty_server_nginx_templates(self):
        if not shutil.which('nginx'): self.skipTest('nginx executable unavailable')
        # Real nginx -t for a fresh empty inventory, no privileged listeners or service mutations.
        for name in ('sites','tls','runtime'): (self.base/name).mkdir()
        config=self.base/'nginx.conf'
        commands='source "$1"; preview_main_config "$2/sites" "$2/runtime" 18080 "$2/tls" > "$2/nginx.conf"; preview_tls_default_config 18444 > "$2/tls/00-default.conf"'
        subprocess.run(['bash','-ec',commands,'fixture',str(ROOT/'panel-agent/drivers/nginx/preview-config.sh'),str(self.base)],check=True)
        r=subprocess.run(['nginx','-t','-c',str(config),'-p',str(self.base)+'/'],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(list((self.base/'sites').iterdir()),[])
        self.assertIn('ssl_reject_handshake on;', (self.base/'tls/00-default.conf').read_text())

if __name__=='__main__': unittest.main(verbosity=2)
