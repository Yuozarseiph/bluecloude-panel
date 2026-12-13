#!/usr/bin/env python3
"""Synthetic credential transport and fail-closed regression; no real API or password."""
import json
import os
import pathlib
import errno
import pty
import select
import sys
import termios
import time
import runpy
import socket
import tempfile
import threading
import unittest
from unittest import mock

HELPER = pathlib.Path(__file__).with_name('qa_credentials.py')
H = runpy.run_path(str(HELPER))


class QACredentials(unittest.TestCase):
    def test_validate(self):
        self.assertEqual(H['validate']({'login': ' user ', 'password': 'synthetic secret'}), ('user', 'synthetic secret'))
        for value in (None, {}, {'login': '', 'password': 'x'}, {'login': 'user', 'password': ''}, {'login': 'user', 'password': 'x'*4097}):
            with self.subTest(value=type(value)), self.assertRaises(ValueError):
                H['validate'](value)

    def test_receive(self):
        with tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_UNIX) as server:
            path = str(pathlib.Path(d)/'credentials.sock')
            server.bind(path)
            os.chmod(path, 0o600)
            server.listen(1)
            def serve():
                conn, _ = server.accept()
                with conn:
                    conn.sendall(json.dumps({'login': 'qa-user', 'password': 'synthetic only'}).encode())
            th = threading.Thread(target=serve, daemon=True)
            th.start()
            self.assertEqual(H['receive'](path), ('qa-user', 'synthetic only'))
            th.join(2)
            self.assertFalse(th.is_alive())

    def test_reject_wide_or_symlink(self):
        with tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_UNIX) as server:
            p = pathlib.Path(d)/'credentials.sock'
            server.bind(str(p))
            os.chmod(p, 0o666)
            with self.assertRaises(ValueError):
                H['receive'](str(p))
            os.chmod(p, 0o600)
            alias = pathlib.Path(d)/'alias'
            alias.symlink_to(p)
            with self.assertRaises(ValueError):
                H['receive'](str(alias))

    def test_failed_shared_transport_never_reprompts(self):
        with mock.patch.dict(os.environ, {'BLUECLOUDE_QA_SOCKET': '/nonexistent/credentials.sock'}):
            with self.assertRaisesRegex(SystemExit, 'Shared QA credentials unavailable'):
                H['credentials']()
            self.assertNotIn('BLUECLOUDE_QA_SOCKET', os.environ)


    def test_retry_only_429(self):
        with mock.patch.object(H['retry_login'].__globals__['time'], 'sleep') as sleep:
            request = mock.Mock(side_effect=[(429, {}, ''), (200, {}, '')])
            self.assertEqual(H['retry_login'](request)[0], 200)
            sleep.assert_called_once_with(60)
            request = mock.Mock(return_value=(401, {}, ''))
            self.assertEqual(H['retry_login'](request)[0], 401)
            request.assert_called_once()

    def test_verified_prompt_login_logout(self):
        globals_ = H['verified_prompt'].__globals__
        for role in ('admin', 'user'):
            with self.subTest(role=role), mock.patch.dict(globals_, {'prompt': lambda: ('qa-user', 'synthetic-only')}), \
                    mock.patch.object(globals_['pathlib'].Path, 'read_text', return_value='8443'), \
                    mock.patch.object(globals_['ssl'], 'create_default_context'), \
                    mock.patch.object(globals_['http'].client, 'HTTPSConnection') as connect:
                connection = connect.return_value
                replies = []
                for status, data, header in ((200, {}, '__Host-bluecloude_session=fixture; Secure'),
                        (200, {'role': role, 'login': 'qa-user', 'csrf_token': 'fixture-csrf'}, ''), (200, {'status': 'ok'}, '')):
                    response = mock.Mock(status=status)
                    response.read.return_value = json.dumps(data).encode()
                    response.getheader.return_value = header
                    replies.append(response)
                connection.getresponse.side_effect = replies
                if role == 'admin':
                    self.assertEqual(H['verified_prompt'](), ('qa-user', 'synthetic-only'))
                else:
                    with self.assertRaisesRegex(ValueError, 'role'):
                        H['verified_prompt']()
                calls = connection.request.call_args_list
                self.assertEqual([x.args[1] for x in calls], ['/api/v1/auth/login', '/api/v1/auth/session', '/api/v1/auth/logout'])
                self.assertEqual(calls[-1].args[3]['X-CSRF-Token'], 'fixture-csrf')
                self.assertEqual(calls[-1].args[3]['Cookie'], '__Host-bluecloude_session=fixture')

    def test_hidden_terminal_prompt(self):
        # Exercise the actual helper on a PTY; never use a real password.
        pid, fd = pty.fork()
        if pid == 0:
            os.execv(sys.executable, [sys.executable, '-I', '-B', '-c',
                "import runpy,sys; u,p=runpy.run_path(sys.argv[1])['prompt'](); assert (u,p)==('qa-user','synthetic-only-secret'); print('PROMPT_OK')", str(HELPER)])
        output = bytearray()
        deadline = time.monotonic() + 10
        reaped = False
        def wait_for(marker):
            while marker not in output:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
                    raise AssertionError('terminal prompt timed out')
                try:
                    chunk = os.read(fd, 4096)
                except OSError as exc:
                    if exc.errno == errno.EIO:
                        break
                    raise
                if not chunk:
                    break
                output.extend(chunk)
            self.assertIn(marker, output)
        try:
            wait_for(b'Administrator username (required):')
            os.write(fd, b'qa-user\n')
            wait_for(b'Administrator password (hidden):')
            while termios.tcgetattr(fd)[3] & termios.ECHO:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.01)
            os.write(fd, b'synthetic-only-secret\n')
            wait_for(b'PROMPT_OK')
            _, status = os.waitpid(pid, 0)
            reaped = True
            self.assertEqual(status, 0)
            self.assertNotIn(b'synthetic-only-secret', output)
        finally:
            if not reaped:
                try: os.kill(pid, 9)
                except ProcessLookupError: pass
                os.waitpid(pid, 0)
            os.close(fd)


if __name__ == '__main__':
    unittest.main(verbosity=2)
