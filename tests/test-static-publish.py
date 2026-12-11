#!/usr/bin/env python3
"""Independent archive, atomic publication and rollback tests; no installed state."""
import importlib.util
import io
import base64
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import contextlib
import fcntl
import zipfile

spec = importlib.util.spec_from_file_location('publisher', Path(__file__).resolve().parents[1] / 'installer/static-publish-request.py')
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


def bundle(entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for name, body in entries:
            z.writestr(name, body)
    return out.getvalue()


class StaticBundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.site = self.root / 'site'
        self.site.mkdir(mode=0o755)
        (self.site / 'index.html').write_bytes(b'old')
        self.backup = self.root / 'backup'
        self.pending = self.root / 'pending'
        self.owner = os.getuid()
        self.good = bundle([('index.html', b'new'), ('assets/site.css', b'body{color:red}'), ('assets/app.js', b'console.log(1)')])

    def tearDown(self):
        self.temp.cleanup()

    def publish(self, data, check=lambda: None):
        publisher.publish(self.site, self.backup, self.pending, data, check, self.owner)

    def edit(self, action, path, check=lambda: None, revision=None, **extra):
        revision = revision or publisher.manifest(self.site, self.owner)['revision']
        command = json.dumps(dict(action=action, path=path, revision=revision, **extra)).encode()
        publisher.edit(self.site, self.backup, self.pending, command, check, self.owner)

    @unittest.skipUnless(os.geteuid()==0, 'root-owned disposable worker fixture required')
    def test_worker_authorization_before_mutation(self):
        base=self.root/'etc'; base.mkdir(mode=0o755)
        (base/'phase0-installed').write_text(publisher.RELEASE+'\n')
        (base/'panel-domain').write_text('panel.test\n')
        for d in ('preview-sites','preview-tls-conf'):
            (base/d).mkdir(mode=0o755); (base/d/'example.test.conf').write_text('fixture')
        docs=self.root/'docs'; docs.mkdir(mode=0o755)
        backups=docs/'.bluecloude-backups'; backups.mkdir(mode=0o700)
        self.site.rename(docs/'example.test'); site=docs/'example.test'
        lock=self.root/'hosting.lock'
        raw=f'publish example.test {len(self.good)}\n'.encode()+self.good
        for decision in (b'',b'no\n',b'commit\n'):
            class Input(io.BytesIO):
                def readline(inner, size=-1):
                    if inner.tell()==len(raw):
                        with open(lock,'rb') as competing:
                            with self.assertRaises(BlockingIOError): fcntl.flock(competing,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    return super().readline(size)
            output=io.StringIO()
            with patch.multiple(publisher,BASE=base,DOCS=docs,BACKUPS=backups,LOCK=lock), patch.object(publisher.sys,'stdin',SimpleNamespace(buffer=Input(raw+decision))), patch.object(publisher,'verify',lambda *_: None), contextlib.redirect_stdout(output):
                if decision!=b'commit\n':
                    with self.assertRaises(publisher.Conflict): publisher.main()
                    self.assertEqual((site/'index.html').read_bytes(),b'old')
                else:
                    self.assertEqual(publisher.main()['status'],'ok')
                    self.assertEqual((site/'index.html').read_bytes(),b'new')
            self.assertEqual(output.getvalue(),'ready\n')

    def test_file_manager_roundtrip(self):
        self.edit('mkdir', 'assets')
        self.assertIn('assets', publisher.manifest(self.site, self.owner)['directories'])
        self.edit('create', 'assets/a.txt', content='')
        self.edit('replace', 'assets/a.txt', content=base64.b64encode(b'updated').decode())
        m = publisher.manifest(self.site, self.owner)
        result = publisher.read_file(self.site, json.dumps(dict(action='read', path='assets/a.txt', revision=m['revision'])).encode(), self.owner)
        self.assertEqual(base64.b64decode(result['content']), b'updated')
        self.edit('copy', 'assets', destination='second')
        self.edit('move', 'second/a.txt', destination='second/b.txt')
        self.assertEqual((self.site/'second/b.txt').read_bytes(), b'updated')
        self.edit('delete', 'second')
        self.assertFalse((self.site/'second').exists())
        publisher.restore(self.site, self.backup, self.pending, lambda: None, self.owner)
        self.assertEqual((self.site/'second/b.txt').read_bytes(), b'updated')

    def test_atomic_batch_and_archive(self):
        def batch(commands):
            revision = publisher.manifest(self.site, self.owner)['revision']
            publisher.edit(self.site, self.backup, self.pending,
                           json.dumps(dict(action='batch', revision=revision, commands=commands)).encode(),
                           lambda: None, self.owner)
        batch([dict(action='mkdir', path='assets'), dict(action='create', path='assets/a.txt', content='YQ=='), dict(action='create', path='assets/b.txt', content='Yg==')])
        before = publisher.manifest(self.site, self.owner)
        with self.assertRaises((publisher.Invalid, publisher.Conflict)):
            batch([dict(action='delete', path='assets/a.txt'), dict(action='create', path='../escape.txt', content='')])
        self.assertEqual(publisher.manifest(self.site, self.owner), before)
        self.assertEqual((self.site/'assets/a.txt').read_bytes(), b'a')
        self.assertFalse(self.pending.exists())
        request = dict(action='archive', paths=['assets'], revision=before['revision'])
        response = publisher.read_file(self.site, json.dumps(request).encode(), self.owner)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(response['content']))) as archive:
            self.assertEqual(archive.read('assets/a.txt'), b'a')
            self.assertEqual(archive.read('assets/b.txt'), b'b')
            self.assertNotIn('index.html', archive.namelist())
        batch([dict(action='delete', path='assets/a.txt'), dict(action='delete', path='assets/b.txt')])
        self.assertEqual(list((self.site/'assets').iterdir()), [])
        publisher.restore(self.site, self.backup, self.pending, lambda: None, self.owner)
        self.assertEqual(publisher.manifest(self.site, self.owner), before)

    def test_extract_into_folder(self):
        self.edit('mkdir', 'assets')
        fragment = bundle([('a.txt', b'one'), ('nested/b.txt', b'two')])
        self.edit('extract', 'assets', content=base64.b64encode(fragment).decode())
        self.assertEqual((self.site/'assets/nested/b.txt').read_bytes(), b'two')
        before = publisher.manifest(self.site, self.owner)
        for fragment in [bundle([('a.txt', b'overwrite')]), bundle([('../escape.txt', b'bad')]), bundle([('new.php', b'bad')])]:
            with self.assertRaises((publisher.Invalid, publisher.Conflict)):
                self.edit('extract', 'assets', content=base64.b64encode(fragment).decode())
            self.assertEqual(publisher.manifest(self.site, self.owner), before)
            self.assertFalse(self.pending.exists())

    def test_revision_and_security(self):
        before = publisher.manifest(self.site, self.owner)['revision']
        self.edit('replace', 'index.html', content=base64.b64encode(b'new').decode())
        self.assertNotEqual(before, publisher.manifest(self.site, self.owner)['revision'])
        with self.assertRaises(publisher.Conflict): self.edit('mkdir', 'stale', revision=before)
        for path in ('../escape.txt', '/escape.txt', 'x\\escape.txt', '.', '..', '..env', 'secret.php', '.php', 'a//b.txt', 'a/../x.txt'):
            with self.subTest(path=path), self.assertRaises((publisher.Invalid, publisher.Conflict)):
                self.edit('create', path, content='')
        for action, path, extra in [('delete','index.html',{}),('move','index.html',{'destination':'other.html'}),('replace','index.html',{'content':''}),('create','other.txt',{'content':'!!!'}),('create','big.txt',{'content':base64.b64encode(b'a'*(publisher.MAX_EDIT_FILE+1)).decode()}),('create','INDEX.HTML',{'content':'YQ=='})]:
            with self.subTest(action=action,path=path), self.assertRaises((publisher.Invalid,publisher.Conflict)):
                self.edit(action,path,**extra)
        self.assertEqual((self.site/'index.html').read_bytes(),b'new')
        self.assertFalse(self.pending.exists())
        self.assertFalse((self.root/'escape.txt').exists())

    def test_edit_rollback_and_read_refusal(self):
        def fail(): raise publisher.Conflict('verification failed')
        with self.assertRaises(publisher.Conflict): self.edit('mkdir','assets',check=fail)
        self.assertFalse((self.site/'assets').exists())
        self.assertFalse(self.backup.exists())
        self.assertFalse(self.pending.exists())
        (self.site/'bad.txt').symlink_to('/etc/passwd')
        with self.assertRaises(publisher.Conflict): publisher.read_file(self.site,b'{}',self.owner)

    def test_hidden_config_roundtrip_and_private_paths(self):
        self.publish(bundle([('index.html', b'new'), ('.htaccess', b'RewriteEngine On'), ('assets/.gitignore', b'*.tmp')]))
        m = publisher.manifest(self.site, self.owner)
        self.assertIn('.htaccess', [f['path'] for f in m['files']])
        self.edit('replace', '.htaccess', content=base64.b64encode(b'# edited').decode())
        m = publisher.manifest(self.site, self.owner)
        result = publisher.read_file(self.site, json.dumps(dict(action='read', path='.htaccess', revision=m['revision'])).encode(), self.owner)
        self.assertEqual(base64.b64decode(result['content']), b'# edited')
        result = publisher.read_file(self.site, json.dumps(dict(action='archive', paths=[''], revision=m['revision'])).encode(), self.owner)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(result['content']))) as z:
            self.assertEqual(z.read('.htaccess'), b'# edited')
        for path in ('.htaccess/file.txt', '.hidden/../index.html', '.git/escape.php', '..env', '.env/../index.html'):
            with self.subTest(path=path), self.assertRaises((publisher.Invalid, publisher.Conflict)):
                self.edit('create', path, content='')
        with self.assertRaises((publisher.Invalid, publisher.Conflict)):
            self.edit('mkdir', '.htaccess')
        self.assertEqual((self.site/'.htaccess').read_bytes(), b'# edited')
        publisher.restore(self.site, self.backup, self.pending, lambda: None, self.owner)
        self.assertEqual((self.site/'.htaccess').read_bytes(), b'RewriteEngine On')

    def test_env_hidden_directory_permissions_and_transfer(self):
        # Old metadata remains readable; a staged edit tightens its permissions.
        (self.site/'.htaccess').write_bytes(b'old metadata')
        (self.site/'.htaccess').chmod(0o644)
        publisher.manifest(self.site, self.owner)
        self.edit('create', '.env', content='')
        self.assertEqual(stat.S_IMODE((self.site/'.env').stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.site/'.htaccess').stat().st_mode), 0o600)
        self.edit('replace', '.env', content=base64.b64encode(b'KEY=dummy').decode())
        self.edit('copy', '.env', destination='.env.local')
        self.edit('mkdir', '.config')
        self.edit('move', '.env.local', destination='.config/settings')
        self.assertEqual(stat.S_IMODE((self.site/'.config').stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.site/'.config/settings').stat().st_mode), 0o600)
        self.assertEqual((self.site/'.config/settings').read_bytes(), b'KEY=dummy')
        for action,path,dest in [('move','.env','exposed.txt'),('copy','.config/settings','exposed.txt'),('move','.config','config')]:
            with self.assertRaises(publisher.Invalid):
                self.edit(action,path,destination=dest)
        rev=publisher.manifest(self.site,self.owner)['revision']
        result=publisher.read_file(self.site,json.dumps(dict(action='read',path='.env',revision=rev)).encode(),self.owner)
        self.assertEqual(base64.b64decode(result['content']),b'KEY=dummy')
        self.edit('delete','.env')
        publisher.restore(self.site,self.backup,self.pending,lambda:None,self.owner)
        self.assertEqual((self.site/'.env').read_bytes(),b'KEY=dummy')
        self.assertEqual(stat.S_IMODE((self.site/'.env').stat().st_mode),0o600)
        self.assertFalse((self.site/'exposed.txt').exists())

    def test_private_zip_roundtrip_and_unsafe_existing_secret(self):
        self.publish(bundle([('index.html',b'new'),('.env',b'KEY=dummy'),('.config/settings',b'x'),('assets/.env.local',b'y')]))
        self.assertEqual(stat.S_IMODE((self.site/'.config').stat().st_mode),0o700)
        for name in ('.env','.config/settings','assets/.env.local'):
            self.assertEqual(stat.S_IMODE((self.site/name).stat().st_mode),0o600)
        self.edit('extract','',content=base64.b64encode(bundle([('.git/config',b'z')])).decode())
        self.assertEqual(stat.S_IMODE((self.site/'.git/config').stat().st_mode),0o600)
        self.edit('extract','.config',content=base64.b64encode(bundle([('a.txt',b'x')])).decode())
        self.assertEqual(stat.S_IMODE((self.site/'.config/a.txt').stat().st_mode),0o600)
        m=publisher.manifest(self.site,self.owner)
        data=publisher.read_file(self.site,json.dumps(dict(action='archive',paths=[''],revision=m['revision'])).encode(),self.owner)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(data['content']))) as z:
            self.assertEqual(z.read('.env'),b'KEY=dummy')
        (self.site/'.env').chmod(0o644)
        with self.assertRaises(publisher.Conflict): publisher.manifest(self.site,self.owner)

    def test_roundtrip(self):
        self.publish(self.good)
        self.assertEqual((self.site / 'index.html').read_bytes(), b'new')
        self.assertEqual((self.backup / 'index.html').read_bytes(), b'old')
        self.assertEqual(len(publisher.manifest(self.site, self.owner)['files']), 3)
        publisher.restore(self.site, self.backup, self.pending, lambda: None, self.owner)
        self.assertEqual((self.site / 'index.html').read_bytes(), b'old')
        publisher.restore(self.site, self.backup, self.pending, lambda: None, self.owner)
        self.assertEqual((self.site / 'assets/app.js').read_bytes(), b'console.log(1)')
        self.publish(bundle([('index.html', b'third')]))
        self.assertEqual((self.site / 'index.html').read_bytes(), b'third')
        self.assertEqual((self.backup / 'index.html').read_bytes(), b'new')
        self.assertFalse(self.pending.exists())

    def test_invalid_archive_preserves_site(self):
        symlink = zipfile.ZipInfo('link.txt'); symlink.create_system = 3; symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        invalid = [b'not a zip', bundle([('nested/index.html', b'x')]), bundle([('index.html', b'')])]
        for name in ['../escape.txt', '/escape.txt', 'x/../../escape.txt', 'x\\escape.txt', '..env', '.php', 'secret.php', 'secret.PHP', 'a.zip', 'a//b.txt', '.hidden/../x.txt', '.hidden/file.php']:
            invalid.append(bundle([('index.html', b'new'), (name, b'x')]))
        invalid.extend([bundle([('index.html', b'new'), (symlink, b'/etc/passwd')]),
                        bundle([('index.html', b'new'), ('INDEX.HTML', b'bad')]),
                        bundle([('index.html', b'new'), ('Assets/a.txt', b'x'), ('assets/b.txt', b'y')]),
                        bundle([('index.html', b'new'), ('a.txt', b'x'), ('a.txt/b.txt', b'y')]),
                        bundle([('index.html', b'new'), ('big.txt', b'x'*(publisher.MAX_FILE+1))]),
                        bundle([('index.html', b'new')]+[(f'{i}.txt', b'x') for i in range(256)])])
        for bad in invalid:
            with self.subTest(length=len(bad)):
                with self.assertRaises((publisher.Invalid, publisher.Conflict, zipfile.BadZipFile)):
                    self.publish(bad)
                self.assertEqual((self.site / 'index.html').read_bytes(), b'old')
                self.assertFalse(self.pending.exists())
                self.assertFalse(self.backup.exists())
        self.assertFalse((self.root / 'escape.txt').exists())

    def test_live_verification_failure_rolls_back(self):
        def fail(): raise publisher.Conflict('simulated verification failure')
        with self.assertRaises(publisher.Conflict): self.publish(self.good, fail)
        self.assertEqual((self.site / 'index.html').read_bytes(), b'old')
        self.assertFalse(self.backup.exists())
        self.assertFalse(self.pending.exists())
        self.publish(self.good)
        with self.assertRaises(publisher.Conflict): publisher.restore(self.site, self.backup, self.pending, fail, self.owner)
        self.assertEqual((self.site / 'index.html').read_bytes(), b'new')
        self.assertEqual((self.backup / 'index.html').read_bytes(), b'old')

    def test_refuse_unsafe_existing_tree(self):
        (self.site / 'bad.txt').symlink_to('/etc/passwd')
        with self.assertRaises(publisher.Conflict): self.publish(self.good)
        (self.site / 'bad.txt').unlink()
        os.link(self.site / 'index.html', self.site / 'other.txt')
        with self.assertRaises(publisher.Conflict): self.publish(self.good)
        self.assertFalse(self.pending.exists())

    def test_interrupted_operation_not_overwritten(self):
        self.pending.mkdir()
        (self.pending / 'index.html').write_bytes(b'keep')
        with self.assertRaises(publisher.Conflict): self.publish(self.good)
        self.assertEqual((self.pending / 'index.html').read_bytes(), b'keep')


if __name__ == '__main__':
    os.umask(0o022)
    unittest.main(verbosity=2)
