#!/usr/bin/env python3
"""Mock Playwright/Node only; verify real shell preflight prompts and ordering."""
import os
import pathlib
import pty
import pwd
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

class BrowserPreparation(unittest.TestCase):
    def run_case(self, mode, answer=None):
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)
            (base/'node_modules/.bin').mkdir(parents=True)
            (base/'package-lock.json').write_text('{}')
            mock=base/'node_modules/.bin/playwright'
            mock.write_text('#!/bin/sh\necho "$*" >> "$CALLS"\nif [ "$1" = install-deps ]; then touch "$READY"; fi\n')
            mock.chmod(0o755)
            node=base/'node'
            node.write_text('#!/bin/sh\necho launch >> "$CALLS"\nif [ "$MODE" = ok ] || [ -f "$READY" ]; then exit 0; fi\nif [ "$MODE" = missing ]; then echo "error while loading shared libraries: libnspr4.so" >&2; else echo "other launch error" >&2; fi\nexit 1\n')
            node.chmod(0o755)
            script=base/'prepare-browser.sh'
            script.write_bytes((ROOT/'tests/prepare-browser.sh').read_bytes())
            env=dict(os.environ,PATH=str(base)+':/usr/bin:/bin',MODE=mode,CALLS=str(base/'calls'),READY=str(base/'ready'))
            preexec=None
            if os.geteuid()==0:
                account=pwd.getpwnam('nobody')
                for path in [base,*base.rglob('*')]: os.chown(path,account.pw_uid,account.pw_gid)
                def drop():
                    os.setgroups([]);os.setgid(account.pw_gid);os.setuid(account.pw_uid)
                preexec=drop
            master=slave=None
            try:
                stdin=subprocess.DEVNULL
                if answer is not None:
                    master,slave=pty.openpty(); stdin=slave
                proc=subprocess.Popen(['/bin/bash',str(script)],cwd=base,env=env,stdin=stdin,stdout=subprocess.PIPE,stderr=subprocess.PIPE,preexec_fn=preexec)
                if master is not None:
                    os.close(slave);slave=None
                    os.write(master,(answer+'\n').encode())
                try: out,err=proc.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill();proc.communicate();raise
                calls=(base/'calls').read_text().splitlines()
                return proc.returncode,calls,(out+err).decode()
            finally:
                if master is not None: os.close(master)
                if slave is not None: os.close(slave)
    def test_existing_dependencies(self):
        rc,calls,_=self.run_case('ok');self.assertEqual(rc,0);self.assertEqual(calls,['install chromium','launch'])
    def test_missing_no_terminal(self):
        rc,calls,out=self.run_case('missing');self.assertNotEqual(rc,0);self.assertNotIn('install-deps chromium',calls);self.assertIn('Interactive approval required',out)
    def test_missing_approved(self):
        rc,calls,out=self.run_case('missing','YES');self.assertEqual(rc,0,out);self.assertEqual(calls,['install chromium','launch','install-deps chromium','launch'])
    def test_missing_declined(self):
        rc,calls,_=self.run_case('missing','NO');self.assertNotEqual(rc,0);self.assertNotIn('install-deps chromium',calls)
    def test_unrelated_error_not_repaired(self):
        rc,calls,_=self.run_case('other','YES');self.assertNotEqual(rc,0);self.assertNotIn('install-deps chromium',calls)

if __name__=='__main__': unittest.main(verbosity=2)
