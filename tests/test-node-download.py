#!/usr/bin/env python3
"""Exercise the real curl retry and checksum gate using a local TLS fixture."""
import hashlib
import http.server
import io
import os
from pathlib import Path
import platform
import shlex
import shutil
import socket
import ssl
import subprocess
import tarfile
import tempfile
import threading
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'installer/prepare-node.sh'
ARCH = {'x86_64': 'x64', 'aarch64': 'arm64'}[platform.machine()]
NAME = f'node-v22.24.0-linux-{ARCH}.tar.xz'


def archive():
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w:xz') as tar:
        for name, body in [('node', b'#!/bin/sh\necho v22.24.0\n'), ('npm', b'#!/bin/sh\nexit 0\n')]:
            info = tarfile.TarInfo('fixture/bin/' + name)
            info.size, info.mode = len(body), 0o755
            tar.addfile(info, io.BytesIO(body))
    return out.getvalue()


class DownloadTest(unittest.TestCase):
    def run_fixture(self, interrupted=False, corrupt=False):
        data = archive()
        checksum = ('0' * 64 if corrupt else hashlib.sha256(data).hexdigest())
        payloads = {'SHASUMS256.txt': f'{checksum}  {NAME}\n'.encode(), NAME: data}
        requests = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                name = self.path.rsplit('/', 1)[-1]
                if name not in payloads:
                    self.send_error(404)
                    return
                requests.append(name)
                body = payloads[name]
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                if interrupted and requests.count(name) == 1:
                    self.wfile.write(body[:len(body) // 2])
                    self.wfile.flush()
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.close_connection = True
                else:
                    self.wfile.write(body)

            def log_message(self, *_):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cert, key = root / 'cert.pem', root / 'key.pem'
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                            '-keyout', str(key), '-out', str(cert), '-days', '1',
                            '-subj', '/CN=nodejs.org', '-addext', 'subjectAltName=DNS:nodejs.org'],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(cert, key)
            server.socket = tls.wrap_socket(server.socket, server_side=True)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                bindir, work = root / 'bin', root / 'work'
                bindir.mkdir(); work.mkdir()
                # Route only the test's curl calls to a local trusted TLS server.
                curl = shutil.which('curl')
                assert curl
                args = [curl, '--noproxy', '*', '--cacert', str(cert), '--connect-to',
                        f'nodejs.org:443:127.0.0.1:{server.server_port}']
                for name, body in [('curl', 'exec ' + shlex.join(args) + ' "$@"'),
                                   ('node', 'echo v0.0.0'), ('npm', 'exit 0')]:
                    path = bindir / name
                    path.write_text('#!/bin/sh\n' + body + '\n')
                    path.chmod(0o755)
                env = dict(os.environ, PATH=f'{bindir}:' + os.environ['PATH'])
                result = subprocess.run(['bash', '-c', 'source "$1" "$2"; node --version',
                                         'test', str(SCRIPT), str(work)], env=env,
                                        capture_output=True, text=True, timeout=30)
                return result, requests, (work / 'node').exists()
            finally:
                server.shutdown(); server.server_close(); worker.join()

    def test_interrupted_manifest_and_archive_retried(self):
        result, calls, extracted = self.run_fixture(interrupted=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(calls, ['SHASUMS256.txt'] * 2 + [NAME] * 2)
        self.assertTrue(extracted)
        self.assertIn('v22.24.0', result.stdout)

    def test_bad_checksum_refuses_extraction(self):
        result, calls, extracted = self.run_fixture(corrupt=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, ['SHASUMS256.txt', NAME])
        self.assertFalse(extracted)


if __name__ == '__main__':
    unittest.main(verbosity=2)
