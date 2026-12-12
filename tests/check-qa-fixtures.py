#!/usr/bin/env python3
"""Fail closed before historical fixed-ID QA touches Linux or MariaDB fixtures.
This is a collision guard, not a reservation. Run only on a quiescent disposable VM.
"""
import argparse
import os
import pwd
import sqlite3
import subprocess

FIXTURES = {'limits': (999901,), 'mariadb': (999901, 999902), 'recovery': (999903,)}


def check(kind):
    ids = FIXTURES[kind]
    with sqlite3.connect('file:/var/lib/hosting-panel/panel.sqlite3?mode=ro', uri=True) as db:
        for aid in ids:
            if db.execute('SELECT 1 FROM users WHERE id=?', (aid,)).fetchone():
                raise ValueError(f'QA ID {aid} already exists in panel')
            name = f'bcacct-{aid}'
            try:
                pwd.getpwnam(name)
            except KeyError:
                pass
            else:
                raise ValueError(f'QA Linux identity {name} already exists')
            for path in (f'/home/{name}', f'/var/lib/hosting-panel-homes/{aid}.json',
                         f'/etc/systemd/system/bluecloude-acct-{aid}.slice',
                         f'/etc/systemd/system/bluecloude-acct-{aid}.slice.d'):
                if os.path.lexists(path):
                    raise ValueError(f'QA ID {aid} has existing filesystem state')
            result = subprocess.run(['/usr/bin/systemctl', 'show', '-p', 'LoadState', '--value', f'bluecloude-acct-{aid}.slice'],
                                    capture_output=True, text=True, timeout=15)
            if result.stdout.strip() != 'not-found':
                raise ValueError(f'QA slice {aid} is present or could not be verified')
    if kind != 'limits':
        for aid in ids:
            prefix = f'bc_{aid}_'
            sql = (f"SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE LEFT(SCHEMA_NAME,{len(prefix)})='{prefix}';"
                   f"SELECT User FROM mysql.user WHERE LEFT(User,{len(prefix)})='{prefix}';")
            result = subprocess.run(['/usr/bin/mariadb', '--no-defaults', '--protocol=socket', '--batch', '--skip-column-names', '-e', sql],
                                    capture_output=True, text=True, timeout=20, check=True)
            if result.stdout.strip():
                raise ValueError(f'QA ID {aid} already has MariaDB objects')
    print(f'PASS: fixed QA fixture collision guard ({kind})')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind', choices=FIXTURES)
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('Root required on disposable Linux QA host')
    try:
        check(args.kind)
    except (OSError, sqlite3.Error, ValueError, subprocess.SubprocessError) as exc:
        # Do not print raw database output or credentials.
        print(f'BLOCKED: fixed QA fixtures unavailable ({type(exc).__name__}); inspect reserved IDs {FIXTURES[args.kind]}. No fixture changes made.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
