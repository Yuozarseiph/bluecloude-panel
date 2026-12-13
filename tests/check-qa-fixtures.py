#!/usr/bin/env python3
"""Read-only collision guard and randomized IDs for disposable live fixtures.

No existing object is removed to clear a collision. Run on a quiescent QA VM.
"""
import argparse
import contextlib
import grp
import os
import pwd
import secrets
import sqlite3
import subprocess

FIXTURES = {'limits': (999901,), 'mariadb': (999901, 999902), 'recovery': (999903,)}


class Collision(ValueError):
    pass


def check(kind, ids=None):
    ids = FIXTURES[kind] if ids is None else tuple(ids)
    if len(ids) != len(FIXTURES[kind]) or len(set(ids)) != len(ids) or any(type(a) is not int or not 1 <= a <= 999999999 for a in ids):
        raise ValueError('Invalid fixture IDs')
    with contextlib.closing(sqlite3.connect('file:/var/lib/hosting-panel/panel.sqlite3?mode=ro', uri=True)) as db:
        for aid in ids:
            if db.execute('SELECT 1 FROM users WHERE id=?', (aid,)).fetchone():
                raise Collision(f'QA ID {aid} already exists in panel')
            name = f'bcacct-{aid}'
            for lookup in (pwd.getpwnam, grp.getgrnam):
                try:
                    lookup(name)
                except KeyError:
                    pass
                else:
                    raise Collision(f'QA Linux identity {name} already exists')
            paths = [f'/home/{name}', f'/var/lib/hosting-panel-homes/{aid}.json',
                     f'/var/lib/bluecloude-backups/{name}', f'/etc/bluecloude-php-accounts/{name}',
                     f'/var/lib/bluecloude-preview-sites/.account-homes/{name}']
            unit = f'bluecloude-acct-{aid}.slice'
            for base in ('/etc/systemd/system', '/run/systemd/system', '/usr/lib/systemd/system'):
                paths.extend((f'{base}/{unit}', f'{base}/{unit}.d', f'{base}/bluecloude-php-account@{name}.service.d'))
            if any(os.path.lexists(p) for p in paths):
                raise Collision(f'QA ID {aid} has existing filesystem state')
            result = subprocess.run(['/usr/bin/systemctl', 'show', '-p', 'LoadState', '-p', 'ActiveState', '-p', 'FragmentPath', '-p', 'DropInPaths', unit],
                                    capture_output=True, text=True, timeout=15)
            props = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
            # systemd can synthesize an unloaded/implicit slice with LoadState=loaded.
            # Accept only an explicitly inactive slice with no fragment or drop-in.
            if set(props) != {'LoadState', 'ActiveState', 'FragmentPath', 'DropInPaths'}:
                raise ValueError('Unable to verify slice state')
            if props['LoadState'] not in ('loaded', 'not-found') or props['ActiveState'] != 'inactive' or props['FragmentPath'] or props['DropInPaths']:
                raise Collision(f'QA slice {aid} has configuration or is active')
            if result.returncode and props['LoadState'] != 'not-found':
                raise ValueError('Unable to query systemd')
    if kind != 'limits':
        for aid in ids:
            prefix = f'bc_{aid}_'
            sql = (f"SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE LEFT(SCHEMA_NAME,{len(prefix)})='{prefix}';"
                   f"SELECT User FROM mysql.user WHERE LEFT(User,{len(prefix)})='{prefix}';")
            result = subprocess.run(['/usr/bin/mariadb', '--no-defaults', '--protocol=socket', '--socket=/run/mysqld/mysqld.sock', '--user=root', '--batch', '--skip-column-names', '-e', sql],
                                    capture_output=True, text=True, timeout=20, check=True)
            if result.stdout.strip():
                raise Collision(f'QA ID {aid} already has MariaDB objects')
    print(f'PASS: QA fixture collision guard ({kind}): {ids}', flush=True)


def allocate(kind):
    # High, random IDs keep disposable fixtures separate from ordinary account IDs.
    # This is not a reservation against a concurrently mutating real installation.
    count = len(FIXTURES[kind])
    for _ in range(12):
        ids = tuple(900000000 + secrets.randbelow(90000000) for _ in range(count))
        if len(set(ids)) != count:
            continue
        try:
            check(kind, ids)
            return ids
        except Collision:
            continue
    raise ValueError('No verified free QA fixture IDs; no changes made')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind', choices=FIXTURES)
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('Root required on disposable Linux QA host')
    try:
        check(args.kind)
    except (OSError, sqlite3.Error, ValueError, subprocess.SubprocessError) as exc:
        print(f'BLOCKED: {type(exc).__name__}: {exc if isinstance(exc, ValueError) else "fixture preflight failed"}. No fixture changes made.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
