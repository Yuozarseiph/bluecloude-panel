#!/usr/bin/env python3
"""Disposable VM only: real account files + MariaDB backup/restore through API."""
import base64
import hashlib
import http.client
import json
import runpy
import importlib.util
import os
import pathlib
import pwd
import secrets
import ssl
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('helpers', ROOT / 'tests/test-gate4-home-files-live.py')
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)


def main():
    if os.geteuid() != 0:
        raise SystemExit('Run only on the disposable VM with sudo.')
    commit = subprocess.check_output(['git', '-c', f'safe.directory={ROOT}', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip()
    if any(pathlib.Path(p).read_text().strip() != commit for p in ('/opt/hosting-panel/current/build-manifest/git-commit', '/etc/hosting-panel/hosting-provision-commit')):
        raise SystemExit('Deploy the matching source commit first.')
    etc = pathlib.Path('/etc/hosting-panel')
    if (etc / 'phase0-installed').read_text().strip() != '0.7.0':
        raise SystemExit('v0.7.0 development VM required.')
    port = int((etc / 'port').read_text())
    ctx = ssl.create_default_context(cafile=str(etc / 'tls/cert.pem'))
    admin = h.login(port, ctx, *runpy.run_path(str(pathlib.Path(__file__).with_name('qa_credentials.py')))['credentials']())
    tag = secrets.token_hex(4)
    login = f'qa-backup-{tag}'
    password = secrets.token_hex(16)
    domain = f'{login}.test'
    db_name = None
    actor = None
    uid = None
    route_created = False
    backup_ids = []
    started_at = int(time.time())

    def call(method, path, session, body=None, expected=200, csrf=True):
        cookie, token = session or ('', '')
        deadline = time.monotonic() + 30
        while True:
            code, result, _ = h.api_req(port, ctx, method, '/api/v1' + path, cookie, token if csrf else '', body)
            if code == expected:
                return result
            # Only known pre-operation contention may be replayed. Never retry
            # 503/unknown outcomes or timeouts, including a failed restore.
            if code == 429 and result in ({'status': 'hosting_busy'}, {'status': 'file_busy'}) and time.monotonic() < deadline:
                time.sleep(.5)
                continue
            status = result.get('status') if isinstance(result, dict) else None
            safe_status = status if isinstance(status, str) and status.isascii() and status.replace('_', '').isalnum() and len(status) < 80 else 'unknown'
            if path.startswith('/account/backups/') and code >= 500:
                print('Recent backup worker diagnostics (private QA report):', flush=True)
                try:
                    subprocess.run(['/usr/bin/journalctl', '-u', 'bluecloude-account@*.service', '--since', f'@{started_at}', '-n', '100', '--no-pager'], check=False, timeout=15)
                    # Inspect effective unit policy without starting a service or
                    # weakening the worker's capabilities. File Manager is a
                    # known working identity-drop comparison on the same host.
                    for unit in ('bluecloude-account@qa-diagnostics.service', 'bluecloude-home-files@qa-diagnostics.service'):
                        print(f'Effective unit policy: {unit}', flush=True)
                        subprocess.run(['/usr/bin/systemctl', 'show', unit, '--no-pager',
                                        '-p', 'FragmentPath', '-p', 'DropInPaths', '-p', 'User', '-p', 'Group',
                                        '-p', 'CapabilityBoundingSet', '-p', 'AmbientCapabilities', '-p', 'NoNewPrivileges',
                                        '-p', 'PrivateUsers', '-p', 'SecureBits'], check=False, timeout=10)
                    try:
                        for line in pathlib.Path('/proc/1/status').read_text().splitlines():
                            if line.startswith(('CapBnd:', 'CapEff:')):
                                mask = int(line.split()[1], 16)
                                print(f'PID 1 {line.split(":")[0]}: setgid={int(bool(mask & (1 << 6)))} setuid={int(bool(mask & (1 << 7)))}', flush=True)
                    except (OSError, ValueError, IndexError):
                        print('PID 1 capability comparison unavailable.', flush=True)
                except (OSError, subprocess.SubprocessError):
                    print('Unable to capture worker journal; run bluecloude logs backup.', flush=True)
            raise AssertionError(f'{method} {path}: HTTP {code}, expected {expected}; status={safe_status}. Inspect bluecloude logs backup.')

    def import_sql(sql):
        return call('POST', '/account/databases/import', actor, {'db_name': db_name, 'sql_base64': base64.b64encode(sql.encode()).decode('ascii')})

    def sql_value():
        return subprocess.check_output(['mariadb', '--no-defaults', '--protocol=socket', '--socket=/run/mysqld/mysqld.sock', '--user=root', '--batch', '--skip-column-names', '-e', 'SELECT v FROM fixture;', '--', db_name], text=True, timeout=10).strip()

    try:
        uid = call('POST', '/admin/users/create', admin, {'login': login, 'password': password, 'role': 'user'}, 201)['id']
        call('POST', '/admin/hosting/account', admin, {'login': login, 'max_sites': 1, 'max_databases': 1})
        actor = h.login(port, ctx, login, password)
        call('POST', '/account/domains', actor, {'action': 'create', 'domain': domain, 'primary': True, 'mode': 'static'}, 201)
        route_created = True
        call('POST', '/account/home-files/op', actor, {'action': 'create', 'path': 'public_html/backup-fixture.txt', 'content': 'ORIGINAL'})
        db = call('POST', '/account/databases/create', actor, {'suffix': 'backupqa'}, 201)
        assert db['db_name'] == f'bc_{uid}_backupqa'
        db_name = db['db_name']
        import_sql("CREATE TABLE fixture(v VARCHAR(32)); INSERT INTO fixture VALUES ('ORIGINAL');")
        assert sql_value() == 'ORIGINAL'
        call('POST', '/account/backups/create', actor, {}, 403, csrf=False)
        backup = call('POST', '/account/backups/create', actor, {})
        source = backup['backup_id']
        backup_ids.append(source)
        assert backup['account_id'] == uid and backup['databases'] == [db_name]
        # Verify streaming backup archive download and SHA-256 integrity header
        dl_conn = http.client.HTTPSConnection('127.0.0.1', port, context=ctx, timeout=60)
        dl_conn.request('POST', '/api/v1/account/backups/download', body=json.dumps({'backup_id': source}).encode('utf-8'), headers={'Origin': f'https://127.0.0.1:{port}', 'Cookie': actor[0], 'X-CSRF-Token': actor[1], 'Content-Type': 'application/json'})
        dl_resp = dl_conn.getresponse()
        dl_bytes = dl_resp.read()
        dl_sha = dl_resp.getheader('X-Backup-SHA256', '')
        dl_ct = dl_resp.getheader('Content-Type', '')
        dl_conn.close()
        assert dl_resp.status == 200 and 'gzip' in dl_ct, f'Backup download failed: HTTP {dl_resp.status} ct={dl_ct}'
        assert len(dl_bytes) == backup['size_bytes'] and hashlib.sha256(dl_bytes).hexdigest() == dl_sha == backup['sha256']
        call('POST', '/account/home-files/op', actor, {'action': 'write', 'path': 'public_html/backup-fixture.txt', 'content': 'CORRUPTED'})
        import_sql("UPDATE fixture SET v='CORRUPTED';")
        assert sql_value() == 'CORRUPTED'
        result = call('POST', '/account/backups/restore', actor, {'backup_id': source})
        assert result['restored'] and result['databases_restored'] == [db_name]
        listing = call('GET', '/account/backups', actor)['backups']
        backup_ids = [item['backup_id'] for item in listing]
        assert source in backup_ids and len(backup_ids) >= 2
        assert all(item.get('restore_eligible') is True for item in listing)
        path = pathlib.Path('/home') / f'bcacct-{uid}' / 'public_html/backup-fixture.txt'
        pw = pwd.getpwnam(f'bcacct-{uid}')
        assert path.read_text() == 'ORIGINAL' and path.stat().st_uid == pw.pw_uid and path.stat().st_gid == pw.pw_gid
        assert sql_value() == 'ORIGINAL'
        print('PASS: API backup/restore retained source and recovery point; real file ownership and MariaDB data restored.')
    finally:
        # Clean only exact fixtures created by this invocation. On failure keep
        # everything for inspection; never delete existing accounts or backups.
        if actor is not None and sys.exc_info()[0] is None:
            for bid in backup_ids:
                call('POST', '/account/backups/delete', actor, {'backup_id': bid})
            if db_name is not None:
                call('POST', '/account/databases/delete', actor, {'db_name': db_name})
            if route_created:
                row = next(item for item in call('GET', '/account/domains', actor)['domains'] if item['domain'] == domain)
                call('POST', '/account/domains', actor, {'action': 'delete', 'domain': domain, 'generation': row['generation']})
            if uid is not None:
                call('POST', '/admin/users/update', admin, {'id': uid, 'role': 'user', 'enabled': False})
        print(f'QA account retained for audit/inspection: {login}')


if __name__ == '__main__':
    main()
