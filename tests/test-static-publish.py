#!/usr/bin/env python3
"""Independent archive, atomic publication and rollback tests; no installed state."""
import importlib.util
import io
import os
from pathlib import Path
import stat
import tempfile
import unittest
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
        for name in ['../escape.txt', '/escape.txt', 'x/../../escape.txt', 'x\\escape.txt', '.env', 'secret.php', 'secret.PHP', 'a.zip', 'a//b.txt', 'a/.hidden/x.txt']:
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
