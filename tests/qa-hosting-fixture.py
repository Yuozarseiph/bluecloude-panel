"""Shared, explicitly disposable native account fixture for acceptance probes.

Never select an existing account or domain. Use the real TLS API and official
termination operation, never direct edits to the live database or root rm.
"""
import contextlib
import json
import os
import pathlib
import pwd
import re
import runpy
import secrets
import ssl
import stat
import subprocess
import time
import urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
ETC = pathlib.Path('/etc/hosting-panel')


def require_disposable_revision():
    if os.geteuid() != 0:
        raise RuntimeError('Run the explicitly disposable QA suite through sudo.')
    head = subprocess.check_output(
        ['/usr/bin/git', '-c', f'safe.directory={ROOT}', '-C', str(ROOT), 'rev-parse', 'HEAD'],
        text=True, timeout=5).strip()
    if (not re.fullmatch(r'[0-9a-f]{40,64}', head)
            or head != pathlib.Path('/opt/hosting-panel/current/build-manifest/git-commit').read_text().strip()
            or head != (ETC / 'hosting-provision-commit').read_text().strip()
            or (ETC / 'phase0-installed').read_text().strip() != '0.7.0'):
        raise RuntimeError('QA requires the matching deployed and provisioned development revision.')
    dirty = subprocess.check_output(
        ['/usr/bin/git', '-c', f'safe.directory={ROOT}', '-C', str(ROOT), 'status', '--porcelain', '--untracked-files=no'],
        text=True, timeout=5)
    if dirty.strip():
        raise RuntimeError('QA requires clean tracked source.')


class Fixture:
    def __init__(self):
        self.helpers = runpy.run_path(str(HERE / 'test-gate4-home-files-live.py'))
        self.port = int((ETC / 'port').read_text().strip())
        self.ctx = ssl.create_default_context(cafile=str(ETC / 'tls/cert.pem'))
        self.cookie = self.csrf = ''
        self.tag = secrets.token_hex(8)
        self.login = 'qa-accept-' + self.tag
        self.uid = None
        self.provisioned = False

    def connect(self):
        credentials = runpy.run_path(str(HERE / 'qa_credentials.py'))
        username, password = credentials['credentials']()
        self.cookie, self.csrf = self.helpers['login'](self.port, self.ctx, username, password)
        del password
        session = self.call('GET', '/auth/session')
        if session.get('role') != 'admin' or session.get('login') != username.lower():
            raise RuntimeError('Administrator required.')

    def call(self, method, route, body=None, expected=200):
        # Only replay exact pre-operation busy responses from these reviewed
        # hosting/file routes, never an ambiguous failure or auth rejection.
        base = route.split('?', 1)[0]
        if base in ('/admin/hosting/account', '/admin/hosting/account/terminate', '/admin/hosting/domains'):
            allowed = {'hosting_busy'}
        elif base.startswith('/admin/hosting/home-files/'):
            allowed = {'file_busy', 'hosting_busy'}
        else:
            allowed = set()
        deadline = time.monotonic() + 30
        while True:
            status, data, _ = self.helpers['api_req'](
                self.port, self.ctx, method, '/api/v1' + route, self.cookie, self.csrf, body)
            if status == expected:
                return data
            if (status == 429 and isinstance(data, dict) and set(data) == {'status'}
                    and data['status'] in allowed and time.monotonic() < deadline):
                time.sleep(.5)
                continue
            # Response bodies can contain credentials. Log only reviewed,
            # fixed error codes, never an arbitrary response body.
            safe_statuses = {'protected_path', 'file_operation_failed', 'file_worker_unavailable',
                             'storage_usage_unavailable', 'storage_quota_exceeded',
                             'inode_quota_exceeded', 'file_busy', 'hosting_busy',
                             'not_found', 'already_exists', 'invalid_path',
                             'invalid_request', 'account_suspended'}
            code = data.get('status') if isinstance(data, dict) else None
            detail = f' ({code})' if isinstance(code, str) and code in safe_statuses else ''
            raise RuntimeError(f'{method} {base}: HTTP {status}{detail}, expected {expected}')

    @property
    def home(self):
        if type(self.uid) is not int or not 1 <= self.uid <= 999999999:
            raise RuntimeError('Invalid newly created fixture ID.')
        return pathlib.Path('/home') / f'bcacct-{self.uid}'

    def create(self):
        data = self.call('POST', '/admin/users/create', {
            'login': self.login, 'role': 'user', 'password': secrets.token_hex(24)}, 201)
        self.uid = data['id']
        home = self.home
        print(f'Created disposable QA identity {self.login} (ID {self.uid}).', flush=True)
        self.call('POST', '/admin/hosting/account', {
            'login': self.login, 'max_sites': 1, 'disk_quota_mb': 64, 'inode_quota': 500})
        self.provisioned = True
        self.identity()
        # Official File Manager prepares public_html and the trash directory.
        self.files('GET', 'list')
        return home

    def identity(self):
        home = self.home
        user = pwd.getpwnam(home.name)
        h = home.lstat()
        record = pathlib.Path('/var/lib/hosting-panel-homes') / f'{self.uid}.json'
        r = record.lstat()
        if (not stat.S_ISREG(r.st_mode) or r.st_uid != 0 or r.st_nlink != 1
                or stat.S_IMODE(r.st_mode) != 0o600):
            raise RuntimeError('Unsafe fixture reservation.')
        if (user.pw_uid < 1000 or user.pw_gid < 1 or user.pw_dir != str(home)
                or user.pw_gecos != f'BlueCloude managed account {self.uid}'
                or not stat.S_ISDIR(h.st_mode) or h.st_uid != 0 or h.st_gid != user.pw_gid
                or stat.S_IMODE(h.st_mode) != 0o750
                or json.loads(record.read_text()) != {'user_id': self.uid, 'uid': user.pw_uid, 'gid': user.pw_gid}):
            raise RuntimeError('Fixture identity or home does not match the reservation.')
        return user

    def files(self, method, operation, body=None, *, expected=200, **query):
        route = '/admin/hosting/home-files/' + operation + '?' + urllib.parse.urlencode({'account_id': self.uid, **query})
        return self.call(method, route, body, expected=expected)

    def terminate(self):
        # The API independently checks the exact newly created login/ID pair.
        self.call('POST', '/admin/hosting/account/terminate', {'user_id': self.uid, 'confirm_login': self.login})
        if os.path.lexists(self.home) or os.path.lexists(pathlib.Path('/var/lib/hosting-panel-homes') / f'{self.uid}.json'):
            raise RuntimeError('Fixture termination did not remove the reserved home.')
        try:
            pwd.getpwnam(self.home.name)
        except KeyError:
            pass
        else:
            raise RuntimeError('Fixture Linux identity still exists.')
        print(f'PASS: disposable fixture {self.login} terminated; audit identity retained.', flush=True)
        self.provisioned = False


@contextlib.contextmanager
def disposable_fixture():
    require_disposable_revision()
    fixture = Fixture()
    try:
        fixture.connect()
        fixture.create()
        yield fixture
    finally:
        # Never guess cleanup for a failed or uncertain provisioning response.
        # Cleanup failure must fail the suite, not turn into a skipped/pass result.
        try:
            if fixture.provisioned:
                try:
                    fixture.terminate()
                except Exception:
                    print(f'Fixture cleanup failed; inspect {fixture.login} (ID {fixture.uid}).', flush=True)
                    raise
            elif fixture.uid is not None:
                print(f'Inspect partial fixture {fixture.login} (ID {fixture.uid}).', flush=True)
        finally:
            if fixture.cookie and fixture.csrf:
                fixture.call('POST', '/auth/logout', {})
