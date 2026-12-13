#!/usr/bin/env python3
"""Offline same-version deployment regression; real temp files/SQLite/exchange,
mock systemd, curl, service identity and listeners. No sudo or live services."""
import hashlib
import os
import pathlib
import shutil
import sqlite3
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
OLD, NEW = 'a' * 40, 'b' * 40

MOCK = r'''#!/bin/sh
name=${0##*/}; active=$FAKE_ROOT/api-active
release=$FAKE_ROOT/opt/hosting-panel/releases/0.7.0
case "$name" in
systemctl)
    case "$1" in
    is-active)
        case "$3" in
        hosting-panel-agent.socket) exit 0;;
        hosting-panel-api.service) test -f "$active"; exit $?;;
        *) exit 1;;
        esac;;
    stop) rm -f "$active";;
    start)
        touch "$active"
        if [ "$(cat "$release/build-manifest/git-commit")" = bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb ] && [ "$SCENARIO" != health-before-migration ]; then
            python3 "$FAKE_ROOT/migrate.py" || exit 1
        fi
        if [ "$SCENARIO" = schema-drift ] && [ "$(cat "$release/build-manifest/git-commit")" = bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb ]; then
            python3 -c 'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute("update schema_migrations set checksum=? where version=9",("0"*64,)); c.commit()' "$FAKE_ROOT/var/lib/hosting-panel/panel.sqlite3"
        fi;;
    esac;;
ss) echo 'LISTEN 0 128 127.0.0.1:8443 0.0.0.0:*';;
stat)
    case "$2" in
    %U:%G) echo root:root;;
    %U:%G:%a) if [ -d "$3" ]; then echo hosting-panel-api:hosting-panel-api:700; else echo hosting-panel-api:hosting-panel-api:600; fi;;
    %U:%G:%a:%h) echo hosting-panel-api:hosting-panel-api:600:1;;
    *) exit 1;;
    esac;;
runuser) while [ "$1" != -- ]; do shift; done; shift; exec "$@";;
curl)
    case "$*" in
    */health) case "$SCENARIO" in health-fail|health-before-migration|schema-drift) exit 22;; esac;;
    *'%{http_code}'*) if [ "$SCENARIO" = auth-fail ]; then printf 200; else printf 401; fi;;
    esac;;
sleep) :;;
*) exit 1;;
esac
exit 0
'''

class DeployRefresh(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.release = self.root/'opt/hosting-panel/releases/0.7.0'
        self.manifest = self.release/'build-manifest'
        self.etc = self.root/'etc/hosting-panel'
        self.db = self.root/'var/lib/hosting-panel/panel.sqlite3'
        self.unit = self.root/'etc/systemd/system/hosting-panel-api.service'
        self.build = self.root/'build'
        self.repo = self.root/'repo'
        for path in (self.manifest, self.etc, self.db.parent, self.unit.parent,
                     self.build, self.release/'bin', self.release/'contracts/api/v1',
                     self.release/'contracts/agent/v1', self.root/'run/lock', self.repo/'installer'):
            path.mkdir(parents=True, exist_ok=True)
        (self.release.parent.parent/'current').symlink_to(self.release)
        (self.etc/'phase0-installed').write_text('0.7.0\n')
        (self.etc/'port').write_text('8443\n')
        (self.root/'api-active').touch()
        (self.manifest/'git-commit').write_text(OLD+'\n')
        (self.manifest/'migration-backup').mkdir()
        (self.manifest/'migration-backup/panel.sqlite3').write_bytes(b'old migration backup')
        (self.release/'contracts/agent/v1/keep').write_text('old agent contract')
        self.unit.write_text('old unit')
        self.new_unit = self.root/'new.unit'; self.new_unit.write_text('new unit')
        for folder in (self.release/'bin', self.build):
            for name, ver in (('panel-api','0.7.0'),('panel-cli','0.7.0'),('panel-admin-bootstrap','0.7.0'),('panel-agent','0.2.0')):
                file = folder/name
                file.write_text(f'#!/bin/sh\n# {folder.name}\nprintf "{ver}\\n"\n'); file.chmod(0o755)
        for name in ('go.mod','go.sum','package-lock.json'):
            (self.build/name).write_text('new dependency '+name)
        shutil.copytree(ROOT/'panel-api/internal/storage/migrations', self.repo/'panel-api/internal/storage/migrations')
        shutil.copytree(ROOT/'contracts/api',self.repo/'contracts/api')
        migrations=sorted((ROOT/'panel-api/internal/storage/migrations').glob('*.sql'))
        with sqlite3.connect(self.db) as c:
            c.execute('create table schema_migrations(version integer primary key, checksum text, applied_at integer)')
            for i,p in enumerate(migrations[:9],1):
                c.executescript(p.read_text())
                c.execute('insert into schema_migrations values (?,?,1)',(i,hashlib.sha256(p.read_bytes().replace(b'\r\n',b'\n')).hexdigest()))
            c.execute('create table fixture(value text)'); c.execute('insert into fixture values ("retained")')
        (self.root/'migrate.py').write_text("""import sqlite3, pathlib, hashlib, os
root=pathlib.Path(os.environ['FAKE_ROOT'])
migrations=sorted((root/'repo/panel-api/internal/storage/migrations').glob('[0-9][0-9][0-9][0-9]_*.sql'))
with sqlite3.connect(root/'var/lib/hosting-panel/panel.sqlite3') as c:
    cur=c.execute('select max(version) from schema_migrations').fetchone()[0]
    for i,p in enumerate(migrations,1):
        if i>cur:
            c.executescript(p.read_text())
            c.execute('insert into schema_migrations values (?,?,1)',(i,hashlib.sha256(p.read_bytes().replace(b'\\r\\n',b'\\n')).hexdigest()))
""")
        self.db.chmod(0o600)
        self.original_db = self.db.read_bytes()
        # Relocate the production constants and waive only the root identity guard.
        # All transaction/rollback logic and filesystem operations are the real script.
        source = (ROOT/'installer/deploy-refresh.sh').read_text()
        for prefix in ('/opt/hosting-panel','/etc/hosting-panel','/var/lib/hosting-panel','/etc/systemd/system','/run/lock'):
            source = source.replace(prefix, str(self.root)+prefix)
        source = source.replace('[[ $EUID == 0 && $# == 4 ]]','[[ $# == 4 ]]')
        self.script = self.repo/'installer/deploy-refresh.sh'; self.script.write_text(source)
        mockdir = self.root/'mock'; mockdir.mkdir()
        mock = mockdir/'mock'; mock.write_text(MOCK); mock.chmod(0o755)
        for name in ('systemctl','stat','runuser','curl','ss','sleep'):
            (mockdir/name).symlink_to(mock)
        self.env = dict(os.environ, PATH=str(mockdir)+':'+os.environ['PATH'],FAKE_ROOT=str(self.root))

    def run_deploy(self, scenario='success', expected=OLD):
        return subprocess.run(['bash',str(self.script),str(self.build),NEW,str(self.new_unit),expected],env=dict(self.env,SCENARIO=scenario),text=True,capture_output=True,timeout=60)

    def assert_old(self):
        self.assertEqual((self.manifest/'git-commit').read_text().strip(),OLD)
        self.assertEqual(self.unit.read_text(),'old unit')
        self.assertTrue((self.root/'api-active').exists())
        self.assertEqual(self.db.read_bytes(),self.original_db)

    def test_success_preserves_agent_state_and_backup(self):
        old_agent=(self.release/'bin/panel-agent').read_bytes()
        result=self.run_deploy(); self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual((self.manifest/'git-commit').read_text().strip(),NEW)
        self.assertEqual((self.release/'bin/panel-agent').read_bytes(),old_agent)
        self.assertEqual((self.release/'bin/panel-api').read_bytes(),(self.build/'panel-api').read_bytes())
        self.assertEqual((self.release/'contracts/agent/v1/keep').read_text(),'old agent contract')
        self.assertEqual(self.unit.read_text(),'new unit')
        with sqlite3.connect(self.db) as c:
            self.assertEqual(c.execute('select max(version) from schema_migrations').fetchone(),(13,))
            self.assertEqual(c.execute('select value from fixture').fetchone(),('retained',))
        self.assertEqual((self.manifest/'schema-version').read_text().strip(),'13')
        self.assertEqual((self.manifest/'refresh-backup/panel.sqlite3').read_bytes(),self.original_db)
        self.assertEqual((self.manifest/'refresh-backup').stat().st_mode & 0o777,0o700)
        self.assertEqual((self.manifest/'migration-backup/panel.sqlite3').read_bytes(),b'old migration backup')
        prev,=self.release.parent.glob('.refresh-previous.*')
        self.assertEqual((prev/'build-manifest/git-commit').read_text().strip(),OLD)
        self.assertTrue((self.root/'api-active').exists())

    def test_health_failure_rolls_back_artifacts(self):
        result=self.run_deploy('health-before-migration'); self.assertNotEqual(result.returncode,0)
        self.assertIn('previous API retained',result.stderr); self.assert_old()

    def upgrade_fixture(self):
        subprocess.run(['python3',str(self.root/'migrate.py')],env=self.env,check=True)
        (self.manifest/'schema-version').write_text('13\n')
        self.original_db=self.db.read_bytes()

    def test_v12_to_v13_preserves_existing_database(self):
        migrations=sorted((ROOT/'panel-api/internal/storage/migrations').glob('*.sql'))
        with sqlite3.connect(self.db) as c:
            for i,p in enumerate(migrations[9:12],10):
                c.executescript(p.read_text());c.execute('insert into schema_migrations values (?,?,1)',(i,hashlib.sha256(p.read_bytes().replace(b'\r\n',b'\n')).hexdigest()))
        (self.manifest/'schema-version').write_text('12\n')
        before=self.db.read_bytes()
        result=self.run_deploy();self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual((self.manifest/'schema-version').read_text().strip(),'13')
        self.assertEqual((self.manifest/'refresh-backup/panel.sqlite3').read_bytes(),before)
        with sqlite3.connect(self.db) as c:
            self.assertEqual(c.execute('select max(version) from schema_migrations').fetchone(),(13,))
            self.assertEqual(c.execute('select value from fixture').fetchone(),('retained',))

    def test_same_schema_refresh(self):
        self.upgrade_fixture()
        result=self.run_deploy(); self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.db.read_bytes(),self.original_db)

    def test_health_failure_after_migration_never_restores_old_api(self):
        result=self.run_deploy('health-fail'); self.assertNotEqual(result.returncode,0)
        self.assertIn('Automatic recovery incomplete',result.stderr)
        self.assertEqual((self.manifest/'git-commit').read_text().strip(),NEW)
        self.assertFalse((self.root/'api-active').exists())
        with sqlite3.connect(self.db) as c: self.assertEqual(c.execute('select max(version) from schema_migrations').fetchone(),(13,))
        self.assertEqual((self.manifest/'refresh-backup/panel.sqlite3').read_bytes(),self.original_db)

    def test_auth_failure_rolls_back_artifacts(self):
        self.upgrade_fixture()
        result=self.run_deploy('auth-fail'); self.assertNotEqual(result.returncode,0)
        self.assertIn('Anonymous access is not denied',result.stderr); self.assert_old()

    def test_stale_commit_refused(self):
        result=self.run_deploy(expected='c'*40); self.assertNotEqual(result.returncode,0)
        self.assertIn('Active revision changed',result.stderr); self.assert_old()

    def test_wrong_schema_refused_before_exchange(self):
        with sqlite3.connect(self.db) as c: c.execute('delete from schema_migrations where version=9')
        self.original_db=self.db.read_bytes()
        result=self.run_deploy(); self.assertNotEqual(result.returncode,0)
        self.assertIn('SQLite ledger differs',result.stderr); self.assert_old()

    def test_schema_drift_blocks_rollback_and_stops_api(self):
        result=self.run_deploy('schema-drift'); self.assertNotEqual(result.returncode,0)
        self.assertIn('Automatic recovery incomplete',result.stderr)
        self.assertEqual((self.manifest/'git-commit').read_text().strip(),NEW)
        self.assertFalse((self.root/'api-active').exists())
        self.assertEqual((self.manifest/'refresh-backup/panel.sqlite3').read_bytes(),self.original_db)

    def test_wrong_binary_version_refused(self):
        (self.build/'panel-api').write_text('#!/bin/sh\necho 0.6.1\n')
        result=self.run_deploy(); self.assertNotEqual(result.returncode,0)
        self.assertIn('Wrong refreshed binary version',result.stderr); self.assert_old()

if __name__=='__main__': unittest.main(verbosity=2)
