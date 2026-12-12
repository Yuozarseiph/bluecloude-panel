#!/usr/bin/env python3
"""Independent readback regression tests; no systemd changes or root needed."""
import contextlib
import importlib.util
import io
import pathlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('limits', ROOT/'installer/apply-account-limits.py')
limits = importlib.util.module_from_spec(spec)
spec.loader.exec_module(limits)


class ReadbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.unit = limits.slice_name(42)
        self.group = '/bluecloude.slice/bluecloude-acct.slice/'+self.unit
        self.root = pathlib.Path(self.tmp.name)
        self.dir = self.root/self.group.lstrip('/')
        self.dir.mkdir(parents=True)
        for name, value in {'cpu.max':'75000 100000','memory.max':'201326592','pids.max':'48'}.items():
            (self.dir/name).write_text(value)
        self.addCleanup(patch.stopall)
        patch.object(limits, 'CGROUP_ROOT', self.root).start()
        self.response = patch.object(limits.subprocess, 'run').start()
        self.show(self.group)

    def show(self, group):
        self.response.return_value = subprocess.CompletedProcess([],0,
            f'ControlGroup={group}\nMemoryMax=201326592\nTasksMax=48\n','')

    def verify(self):
        return limits.verify_slice_config(self.unit,75,192,48)

    def reject(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.verify()

    def test_exact_kernel_readback(self):
        self.assertEqual(self.verify()['cgroup'],str(self.dir))

    def test_missing_or_foreign_control_group(self):
        for group in ('','/system.slice/another.service','/../etc'):
            with self.subTest(group=group):
                self.show(group); self.reject()

    def test_missing_cgroup(self):
        self.dir.rename(self.dir.with_name('removed')); self.reject()

    def test_missing_controller(self):
        (self.dir/'pids.max').unlink(); self.reject()

    def test_cpu_rounded_mismatch_and_unlimited(self):
        for raw in ('74600 100000','max 100000','75000 0','invalid 100000'):
            with self.subTest(raw=raw):
                (self.dir/'cpu.max').write_text(raw); self.reject()

    def test_memory_and_task_mismatch(self):
        (self.dir/'memory.max').write_text('max'); self.reject()
        (self.dir/'memory.max').write_text('201326592')
        (self.dir/'pids.max').write_text('49'); self.reject()


if __name__ == '__main__':
    unittest.main()
