#!/usr/bin/env python3
"""Development QA credentials: hidden terminal prompt or one-shot private Unix socket.
No persistent credential storage; ordinary standalone tests still prompt locally.
"""
import getpass
import http.client
import json
import os
import pathlib
import socket
import ssl
import stat
import struct
import sys
import time
import warnings

SOCKET_ENV = 'BLUECLOUDE_QA_SOCKET'
MAX_PAYLOAD = 8192


def validate(value):
    if (not isinstance(value, dict) or set(value) != {'login', 'password'}
            or not isinstance(value['login'], str) or not value['login'].strip()
            or not isinstance(value['password'], str) or not value['password']
            or len(value['login']) > 128 or len(value['password'].encode('utf-8')) > 4096):
        raise ValueError('Invalid QA credentials')
    return value['login'].strip(), value['password']


def prompt():
    with open('/dev/tty', 'r', encoding='utf-8') as tty_in, open('/dev/tty', 'w', encoding='utf-8') as tty:
        tty.write('Administrator username (required): ')
        tty.flush()
        login = tty_in.readline().strip()
        if not login:
            raise ValueError('Administrator username required')
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            password = getpass.getpass('Administrator password (hidden): ', stream=tty)
    return validate({'login': login, 'password': password})


def receive(path):
    p = pathlib.Path(path)
    parent = p.parent.lstat()
    endpoint = p.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or stat.S_IMODE(parent.st_mode) != 0o700
            or not stat.S_ISSOCK(endpoint.st_mode) or stat.S_IMODE(endpoint.st_mode) != 0o600
            or endpoint.st_uid != parent.st_uid
            or (os.geteuid() != 0 and parent.st_uid != os.geteuid())):
        raise ValueError('Unsafe QA credential socket')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(10)
        conn.connect(path)
        _, peer, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if peer != parent.st_uid:
            raise ValueError('Unexpected QA credential peer')
        with conn.makefile('rb') as stream:
            raw = stream.read(MAX_PAYLOAD + 1)
    if not raw or len(raw) > MAX_PAYLOAD:
        raise ValueError('Invalid QA credential response')
    return validate(json.loads(raw))


def credentials():
    path = os.environ.pop(SOCKET_ENV, None)
    if path is not None:
        # Never silently prompt again if the aggregate credential transport fails.
        try:
            return receive(path)
        except (OSError, ValueError, UnicodeError):
            raise SystemExit('Shared QA credentials unavailable; rerun the aggregate command.') from None
    return prompt()


def retry_login(request):
    """Respect the existing account/global throttle, never retry 401."""
    for attempt in range(6):
        result = request()
        if result[0] != 429 or attempt == 5:
            return result
        print('QA login rate limited; waiting 60 seconds (bounded retry).', file=sys.stderr, flush=True)
        time.sleep(60)


def verified_prompt():
    login, password = prompt()
    base = pathlib.Path('/etc/hosting-panel')
    port = int((base / 'port').read_text().strip())
    origin = f'https://127.0.0.1:{port}'
    ctx = ssl.create_default_context(cafile=str(base / 'tls/cert.pem'))
    def request(method, route, payload=None, cookie='', csrf=''):
        headers = {'Origin': origin, 'Accept': 'application/json'}
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        if cookie:
            headers['Cookie'] = cookie
        if csrf:
            headers['X-CSRF-Token'] = csrf
        conn = http.client.HTTPSConnection('127.0.0.1', port, context=ctx, timeout=15)
        try:
            conn.request(method, '/api/v1/' + route, None if payload is None else json.dumps(payload), headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read(65536)), response.getheader('Set-Cookie', '')
        finally:
            conn.close()
    # Verify once before any authenticated suite. Never replay a rejected password.
    status, _, header = retry_login(lambda: request('POST', 'auth/login', {'login': login, 'password': password}))
    if status != 200 or not header.startswith('__Host-bluecloude_session='):
        raise ValueError(f'Administrator verification failed (HTTP {status})')
    cookie = header.split(';', 1)[0]
    status, session, _ = request('GET', 'auth/session', cookie=cookie)
    if status != 200 or not isinstance(session, dict) or not isinstance(session.get('csrf_token'), str):
        raise ValueError('Administrator session verification failed')
    logout_status, _, _ = request('POST', 'auth/logout', {}, cookie, session['csrf_token'])
    if logout_status != 200 or session.get('role') != 'admin' or session.get('login') != login.lower():
        raise ValueError('Administrator role or logout verification failed')
    return login, password


if __name__ == '__main__':
    if sys.argv[1:] != ['--prompt'] or sys.stdout.isatty():
        raise SystemExit('Internal QA credential prompt; use bluecloude test all or hosting.')
    try:
        login, password = verified_prompt()
        payload = json.dumps({'login': login, 'password': password}, ensure_ascii=False).encode('utf-8')
        if len(payload) > MAX_PAYLOAD:
            raise ValueError('Credential payload too long')
        sys.stdout.buffer.write(payload)
    except (OSError, ValueError, EOFError, KeyboardInterrupt, getpass.GetPassWarning, http.client.HTTPException):
        raise SystemExit('QA administrator verification unsuccessful; authenticated suites will be blocked.') from None
