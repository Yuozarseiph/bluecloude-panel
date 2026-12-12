#!/usr/bin/env python3
"""Local root-only inventory: no credentials, arbitrary SQL or mutations."""
import os
import pathlib
import pwd
import re
import sqlite3
import stat
import sys

DATABASE = pathlib.Path('/var/lib/hosting-panel/panel.sqlite3')

def account_inventory(path=DATABASE):
    owner=pwd.getpwnam('hosting-panel-api').pw_uid
    parent=path.parent.lstat()
    info=path.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=owner or stat.S_IMODE(parent.st_mode)!=0o700:
        raise ValueError('Unsafe state directory')
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=owner or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600:
        raise ValueError('Unsafe private database')
    with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=5) as conn:
        conn.execute('PRAGMA query_only=ON')
        rows=conn.execute("SELECT u.id,u.login_name,u.enabled,COALESCE(l.phase,'active') FROM hosting_accounts h JOIN users u ON h.user_id=u.id LEFT JOIN hosting_account_lifecycle l ON l.user_id=u.id ORDER BY u.id")
        print(f'{"ID":>10}  {"Login":<64}  Login state  Hosting state')
        for aid,login,enabled,phase in rows:
            if not isinstance(aid,int) or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{2,63}',login) or phase not in ('active','suspending','suspended','resuming'):
                raise ValueError('Unexpected account inventory record')
            print(f'{aid:>10}  {login:<64}  {"enabled" if enabled else "disabled":<11}  {phase}')

if __name__=='__main__':
    if os.geteuid()!=0 or len(sys.argv)!=1:
        sys.exit('Run local inventory as root without arguments.')
    try: account_inventory()
    except (OSError,ValueError,KeyError,sqlite3.Error): sys.exit('Unable to read verified account inventory.')
