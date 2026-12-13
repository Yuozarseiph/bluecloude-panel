#!/usr/bin/env python3
"""Regression tests for the disposable storage/root acceptance probes.
Synthetic EDQUOT injection verifies the test itself, not kernel enforcement.
"""
import contextlib
import errno
import io
import os
import pathlib
import runpy
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

HERE = pathlib.Path(__file__).resolve().parent
q = runpy.run_path(str(HERE / 'test-kernel-storage-quota-live.py'))
root = runpy.run_path(str(HERE / 'test-active-hosting-root.py'))
fixture = runpy.run_path(str(HERE / 'qa-hosting-fixture.py'))


class QuotaProbe(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(temp.name)

    def test_real_writes_with_injected_edquot_and_cleanup(self):
        write = os.write
        calls = 0
        def quota(fd, data):
            nonlocal calls
            calls += 1
            if calls == 3:
                raise OSError(errno.EDQUOT, 'synthetic quota')
            return write(fd, data)
        with patch.object(os, 'write', side_effect=quota), contextlib.redirect_stdout(io.StringIO()):
            q['disk_probe'](limit=2, minimum=2)
        self.assertEqual(os.listdir(), [])

    def test_disk_without_edquot_fails(self):
        with self.assertRaisesRegex(AssertionError, 'EDQUOT not proven'):
            q['disk_probe'](limit=1, minimum=1)
        self.assertEqual(os.listdir(), [])

    def test_disk_enospc_is_not_quota(self):
        with patch.object(os, 'write', side_effect=OSError(errno.ENOSPC, 'synthetic full disk')):
            with self.assertRaises(OSError) as exc:
                q['disk_probe'](limit=1, minimum=0)
        self.assertEqual(exc.exception.errno, errno.ENOSPC)
        self.assertEqual(os.listdir(), [])

    def test_inode_edquot_and_cleanup(self):
        original = os.open
        def limited(path, *args, **kwargs):
            if path == 'i-3':
                raise OSError(errno.EDQUOT, 'synthetic quota')
            return original(path, *args, **kwargs)
        with patch.object(os, 'open', side_effect=limited), contextlib.redirect_stdout(io.StringIO()):
            q['inode_probe'](limit=3, minimum=3)
        self.assertEqual(os.listdir(), [])

    def test_inode_without_edquot_fails(self):
        with self.assertRaisesRegex(AssertionError, 'EDQUOT not proven'):
            q['inode_probe'](limit=2, minimum=2)
        self.assertEqual(os.listdir(), [])

    def test_inode_enospc_is_not_quota(self):
        original = os.open
        def full(path, *args, **kwargs):
            if path == 'i-1':
                raise OSError(errno.ENOSPC, 'synthetic full filesystem')
            return original(path, *args, **kwargs)
        with patch.object(os, 'open', side_effect=full):
            with self.assertRaises(OSError) as exc:
                q['inode_probe'](limit=2, minimum=1)
        self.assertEqual(exc.exception.errno, errno.ENOSPC)
        self.assertEqual(os.listdir(), [])

    def test_preflight_separates_missing_tools_off_and_ready(self):
        applier = SimpleNamespace(_home_quota_mount=lambda p: ('/home', False))
        with patch.object(q['shutil'], 'which', return_value=None):
            self.assertIn('tools missing', q['preflight'](pathlib.Path('.'), applier))
        with patch.object(q['shutil'], 'which', return_value='/usr/sbin/tool'):
            self.assertIn('active user quota', q['preflight'](pathlib.Path('.'), applier))
            applier._home_quota_mount = lambda p: ('/home', True)
            with patch.object(os, 'statvfs', return_value=SimpleNamespace(f_bavail=0, f_frsize=4096, f_favail=4096)):
                self.assertIn('Insufficient', q['preflight'](pathlib.Path('.'), applier))
            with patch.object(os, 'statvfs', return_value=SimpleNamespace(f_bavail=65536, f_frsize=4096, f_favail=4096)):
                self.assertIsNone(q['preflight'](pathlib.Path('.'), applier))

    @unittest.skipUnless(os.geteuid() == 0, 'local privileged chroot fixture required')
    def test_real_chroot_and_identity_drop(self):
        # The local test does not mount a filesystem or change any system UID.
        uid = gid = 299991
        home = pathlib.Path('home').resolve()
        home.mkdir(mode=0o750)
        os.chown(home, 0, gid)
        pub = home / 'public_html'
        pub.mkdir(mode=0o750)
        os.chown(pub, uid, gid)
        code = '''import runpy,sys,os
m=runpy.run_path(sys.argv[1]); f=m['tenant_probe']
def test():
    assert os.getresuid()==(299991,)*3 and os.getresgid()==(299991,)*3
    assert os.getcwd()=='/public_html/.qa-quota-local'
    with open('probe','xb') as out: out.write(b'actual tenant')
    assert os.stat('probe').st_uid==299991
    os.unlink('probe')
f.__globals__['disk_probe']=test
f.__globals__['inode_probe']=test
f(sys.argv[2],299991,299991,'local')'''
        subprocess.run([sys.executable, '-I', '-B', '-c', code, str(HERE / 'test-kernel-storage-quota-live.py'), str(home)], check=True, timeout=15)
        self.assertEqual(list(pub.iterdir()), [])


class FixtureErrors(unittest.TestCase):
    def fixture(self, status, response):
        f = fixture['Fixture'].__new__(fixture['Fixture'])
        f.port = 8443
        f.ctx = None
        f.cookie = f.csrf = 'synthetic'
        f.uid = 42
        f.helpers = {'api_req': lambda *args: (status, response, {})}
        return f

    def test_explicit_expected_denial(self):
        f = self.fixture(400, {'status': 'protected_path'})
        self.assertEqual(f.files('POST', 'op', {'action': 'mkdir', 'path': 'new-root'}, expected=400),
                         {'status': 'protected_path'})
        with self.assertRaisesRegex(RuntimeError, r'HTTP 400 \(protected_path\), expected 200'):
            f.files('POST', 'op', {'action': 'mkdir', 'path': 'new-root'})

    def test_unreviewed_response_never_disclosed(self):
        f = self.fixture(503, {'status': 'secret-test-value', 'password': 'secret-test-password'})
        with self.assertRaises(RuntimeError) as error:
            f.files('POST', 'op', {'action': 'mkdir', 'path': 'new-root'})
        self.assertNotIn('secret-test', str(error.exception))
        self.assertIn('HTTP 503', str(error.exception))


class RootProbe(unittest.TestCase):
    def fake(self, mismatch=False, wrong_root=False):
        class Fixture:
            tag = '1234567890abcdef'
            uid = 42
            home = pathlib.Path('/home/bcacct-42')
            def __init__(self):
                self.data = {}
                self.directories = {'public_html'}
                self.relative = 'public_html'
                self.generation = 1
            def call(self, method, route, body=None, expected=200):
                if route == '/admin/hosting/domains':
                    if method == 'POST':
                        assert body['user_id'] == self.uid and body['domain'] == 'qa-root-' + self.tag + '.test'
                        if body['action'] == 'configure':
                            assert body['generation'] == self.generation
                            assert body['relative_root'] not in self.directories
                            self.directories.add(body['relative_root'])
                            self.relative = body['relative_root']
                            self.generation += 1
                        return {'status': 'ok'}
                    return {'domains': [{'domain': 'qa-root-' + self.tag + '.test', 'user_id': self.uid,
                                          'relative_root': self.relative, 'generation': self.generation,
                                          'state': 'active', 'mode': 'static', 'primary': True, 'suspended': False}]}
                assert route == '/admin/preview-sites'
                return {'sites': [{'domain': 'qa-root-' + self.tag + '.test', 'document_root': '/wrong' if wrong_root else str(self.home/self.relative)}]}
            def files(self, method, operation, body=None, *, expected=200, **query):
                if operation == 'read':
                    return {'content': self.data[query['path']]}
                if body['action'] == 'mkdir':
                    assert '/' not in body['path'] and expected == 400
                    assert body['path'] not in self.directories
                    return {'status': 'protected_path'}
                assert expected == 200
                if body['action'] == 'create':
                    assert body['path'].rsplit('/', 1)[0] in self.directories
                    self.data[body['path']] = body['content']
                elif body['action'] == 'delete':
                    for p in body['paths']:
                        del self.data[p]
        f = Fixture()
        @contextlib.contextmanager
        def disposable():
            yield f
        def web(args, **kw):
            if args[-1].startswith('https:'):
                self.assertIn('--cacert', args)
            self.assertNotIn('-k', args)
            self.assertIn('--resolve', args)
            data = f.data.get(f.relative + '/' + 'qa-root-' + f.tag + '.html')
            payload = (('different' if mismatch else data).encode() + b'\n200') if data is not None else b'not found\n404'
            return subprocess.CompletedProcess(args, 0, payload, b'')
        return f, disposable, web

    def test_automatic_root_probes_both_protocols_and_removes(self):
        f, disposable, web = self.fake()
        with patch.object(root['runpy'], 'run_path', return_value={'disposable_fixture': disposable}), patch.object(subprocess, 'run', side_effect=web) as call, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(root['automatic'](), 0)
            self.assertEqual(call.call_count, 10)
            self.assertEqual(f.data, {})
            self.assertEqual(f.directories, {'public_html', 'qa-web-' + f.tag})

    def test_exact_content_required(self):
        _, disposable, web = self.fake(mismatch=True)
        with patch.object(root['runpy'], 'run_path', return_value={'disposable_fixture': disposable}), patch.object(subprocess, 'run', side_effect=web):
            with self.assertRaisesRegex(AssertionError, 'probe mismatch'):
                root['automatic']()

    def test_wrong_reported_root_refuses_mutation(self):
        f, disposable, web = self.fake(wrong_root=True)
        with patch.object(root['runpy'], 'run_path', return_value={'disposable_fixture': disposable}), patch.object(subprocess, 'run', side_effect=web) as call:
            with self.assertRaisesRegex(AssertionError, 'document root differs'):
                root['automatic']()
            self.assertEqual(f.data, {})
            call.assert_not_called()


if __name__ == '__main__':
    unittest.main()
