#!/usr/bin/env python3
"""Disposable schema and root journal tests; never modify installed panel state.
The journal test injects a reload failure. The HTTP/TLS test runs real nginx.
"""
import contextlib
import importlib.util
import os
import pathlib
import pwd
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('managed_domain',ROOT/'installer/managed-domain-request.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


def value(domain='native.test',uid=42,root='public_html',mode='static',suspended=False):
    return dict(domain=domain,user_id=uid,relative_root=root,mode=mode,suspended=suspended)


class Schema(unittest.TestCase):
    def test_v8_to_v9_preserves_legacy_and_constraints(self):
        db=sqlite3.connect(':memory:');db.execute('PRAGMA foreign_keys=ON')
        migrations=sorted((ROOT/'panel-api/internal/storage/migrations').glob('*.sql'))
        self.assertEqual(len(migrations),13)
        for path in migrations[:8]:db.executescript(path.read_text())
        for i in (42,43):
            db.execute("INSERT INTO users(id,login_name,password_hash,role,enabled,created_at,updated_at) VALUES(?,?, 'hash','user',1,1,1)",(i,f'tenant-{i}'))
            db.execute('INSERT INTO hosting_accounts(user_id,max_sites,updated_at) VALUES(?,4,1)',(i,))
        db.execute("INSERT INTO hosting_site_owners VALUES('old.test',43,1)")
        before=db.execute('SELECT * FROM hosting_accounts ORDER BY user_id').fetchall()
        db.executescript(migrations[8].read_text())
        self.assertEqual(db.execute('SELECT * FROM hosting_accounts ORDER BY user_id').fetchall(),before)
        self.assertEqual(db.execute('SELECT * FROM hosting_site_owners').fetchall(),[('old.test',43,1)])
        def reserve(domain,owner,primary=1):
            db.execute('INSERT INTO hosting_site_owners VALUES(?,?,1)',(domain,owner))
            db.execute("INSERT INTO hosting_managed_domains VALUES(?,?,?,?,'static',0,'apply',1,'pending',1)",(domain,owner,domain,primary))
        reserve('native.test',42)
        with self.assertRaises(sqlite3.IntegrityError):reserve('second.test',42)
        with self.assertRaises(sqlite3.IntegrityError):db.execute("UPDATE hosting_site_owners SET user_id=43 WHERE domain='native.test'")
        with self.assertRaises(sqlite3.IntegrityError):db.execute("DELETE FROM hosting_site_owners WHERE domain='native.test'")
        with self.assertRaises(sqlite3.IntegrityError):db.execute("INSERT INTO hosting_managed_domains VALUES('old.test',42,'other',0,'static',0,'apply',1,'pending',1)")
        db.execute("DELETE FROM hosting_managed_domains WHERE domain='native.test'")
        db.execute("DELETE FROM hosting_site_owners WHERE domain='native.test'")
        self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])
        self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(),('ok',))
        db.close()


@unittest.skipUnless(os.geteuid()==0,'root required for root-owned journal')
class Journal(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='bc-native-test-');self.addCleanup(self.temp.cleanup)
        self.base=pathlib.Path(self.temp.name)
        for sub in ('http','tls','docs','certs'): (self.base/sub).mkdir()
        (self.base/'panel-domain').write_text('panel.example.test\n')
        for obj,key,new in ((m,'REGISTRY',self.base/'journal'),(m.php,'PANEL_DIR',self.base),(m.php,'NGINX_HTTP_DIR',self.base/'http'),(m.php,'NGINX_TLS_DIR',self.base/'tls'),(m.php,'DOCS',self.base/'docs'),(m.php,'TLS_CERT_DIR',self.base/'certs')):
            p=patch.object(obj,key,new);p.start();self.addCleanup(p.stop)

    def test_durable_retry_and_remove(self):
        first=value();next_=value(suspended=True)
        with patch.object(m,'desired_from_db',return_value=(first,42)),patch.object(m.php,'run'),patch.object(m.php,'hosting_lock',side_effect=contextlib.nullcontext),patch.object(m,'ensure_certificate'),patch.object(m,'ensure_runtime'),patch.object(m,'reload_nginx'),patch.object(m,'verify_route'):
            m.apply('native.test',1,42);self.assertEqual(m.inspect('native.test'),'managed')
        old=m.pair('native.test')
        with patch.object(m,'desired_from_db',return_value=(next_,42)),patch.object(m.php,'hosting_lock',side_effect=contextlib.nullcontext),patch.object(m,'ensure_certificate'),patch.object(m,'reload_nginx',side_effect=[RuntimeError('injected reload failure'),None]),patch.object(m,'verify_route'):
            with self.assertRaises(RuntimeError):m.apply('native.test',2,42)
        self.assertEqual(m.pair('native.test'),old)
        self.assertTrue(m.load_record('native.test')['pending'])
        with self.assertRaises(ValueError):m.inspect('native.test')
        # Simulate a process death after one of the next vhost files was written.
        m.put(m.php.vhost_paths('native.test')[0],m.render(next_)[0])
        with patch.object(m,'desired_from_db',return_value=(next_,42)),patch.object(m.php,'hosting_lock',side_effect=contextlib.nullcontext),patch.object(m,'ensure_certificate'),patch.object(m,'reload_nginx'),patch.object(m,'verify_route'):
            m.apply('native.test',2,42);m.apply('native.test',2,42)
        self.assertEqual(m.pair('native.test'),m.render(next_));self.assertFalse(m.load_record('native.test')['pending'])
        with patch.object(m,'desired_from_db',return_value=(None,42)),patch.object(m.php,'hosting_lock',side_effect=contextlib.nullcontext),patch.object(m,'reload_nginx'),patch.object(m,'verify_route'):
            m.apply('native.test',3,42);m.apply('native.test',3,42)
        self.assertEqual(m.pair('native.test'),(None,None));self.assertIsNone(m.load_record('native.test'))

    def test_legacy_php_conversion_with_native_peer(self):
        route=value(mode='php')
        m.store_record('native.test',dict(generation=1,current=route,next=None,pending=False))
        for path,data in zip(m.php.vhost_paths('native.test'),m.render(route)):
            m.put(path,data)
        # Production registry is PANEL_DIR / managed-domains. Use the same
        # temporary journal for both workers and exercise real template checks.
        registry=m.php.PANEL_DIR/'managed-domains'
        m.REGISTRY.rename(registry)
        with patch.object(m,'REGISTRY',registry),patch.object(m.php,'load_native_routes',return_value=m):
            with self.assertRaises(ValueError):
                m.php.dynamic_vhost('native.test')
            before=m.pair('native.test')
            m.php.check_root_conflicts('bcacct-43','legacy.test','public_html')
            self.assertEqual(m.pair('native.test'),before)
            with self.assertRaisesRegex(ValueError,'Native managed account'):
                m.php.check_root_conflicts('bcacct-42','legacy.test','other')
            with self.assertRaisesRegex(ValueError,'Native managed account'):
                m.php.check_root_conflicts('bcacct-43','native.test','public_html')
            m.store_record('native.test',dict(generation=2,current=route,next=value(mode='static'),pending=True))
            with self.assertRaisesRegex(ValueError,'recovery pending'):
                m.php.check_root_conflicts('bcacct-43','legacy.test','public_html')
            m.store_record('native.test',dict(generation=1,current=route,next=None,pending=False))
            m.put(m.php.vhost_paths('native.test')[0],before[0]+b'# drift\n')
            with self.assertRaisesRegex(ValueError,'differs from its manifest'):
                m.php.check_root_conflicts('bcacct-43','legacy.test','public_html')

    def test_route_verification_rejects_drift(self):
        route=value(suspended=True)
        m.store_record('native.test',dict(generation=1,current=route,next=None,pending=False))
        for path,data in zip(m.php.vhost_paths('native.test'),m.render(route)):m.put(path,data)
        with patch.object(m.sys,'argv',['managed-domain-request.py','--verify-route','native.test']),patch.object(m,'verify_route') as verify:
            with contextlib.redirect_stdout(__import__('io').StringIO()) as output:
                m.main()
            self.assertEqual(output.getvalue().strip(),'suspended')
            verify.assert_called_once_with('native.test',route)
            m.put(m.php.vhost_paths('native.test')[0],b'drift')
            verify.reset_mock()
            with self.assertRaises(ValueError):m.main()
            verify.assert_not_called()

    def test_reject_stale_worker_account(self):
        first=value()
        with patch.object(m,'desired_from_db',return_value=(first,42)),patch.object(m.php,'run') as run:
            with self.assertRaisesRegex(ValueError,'account differs'):
                m.apply('native.test',1,43)
            run.assert_not_called()
        with patch.object(m,'desired_from_db',side_effect=[(first,42),(value(uid=43),43)]),patch.object(m.php,'run'),patch.object(m.php,'hosting_lock',side_effect=contextlib.nullcontext):
            with self.assertRaisesRegex(ValueError,'account differs'):
                m.apply('native.test',1,42)
        self.assertIsNone(m.load_record('native.test'))
        self.assertEqual(m.pair('native.test'),(None,None))

    def test_primary_designation_does_not_change_serving_journal(self):
        database=self.base/'panel.sqlite3'
        self.addCleanup(database.unlink,missing_ok=True)
        with contextlib.closing(sqlite3.connect(database)) as db, db:
            db.execute('PRAGMA foreign_keys=ON')
            for path in sorted((ROOT/'panel-api/internal/storage/migrations').glob('*.sql')):
                db.executescript(path.read_text())
            db.execute("INSERT INTO users(id,login_name,password_hash,role,enabled,created_at,updated_at) VALUES(42,'primary-fixture','hash','user',1,1,1)")
            db.execute('INSERT INTO hosting_accounts(user_id,max_sites,updated_at) VALUES(42,4,1)')
            routes=[value(),value('other.test',42,'other')]
            for route,primary in zip(routes,(1,0)):
                domain=route['domain']
                db.execute('INSERT INTO hosting_site_owners VALUES(?,42,1)',(domain,))
                db.execute("INSERT INTO hosting_managed_domains VALUES(?,42,?,?,'static',0,'apply',1,'active',1)",(domain,route['relative_root'],primary))
                m.store_record(domain,dict(generation=1,current=route,next=None,pending=False))
                for path,data in zip(m.php.vhost_paths(domain),m.render(route)):m.put(path,data)
        database.chmod(0o600)
        with patch.object(m.php,'DATABASE',database):
            m.verify_all()
            with contextlib.closing(sqlite3.connect(database)) as db, db:
                db.execute("UPDATE hosting_managed_domains SET is_primary=0 WHERE domain='native.test'")
                db.execute("UPDATE hosting_managed_domains SET is_primary=1 WHERE domain='other.test'")
            m.verify_all()
            # The next serving operation must still advance the journal by exactly one.
            with contextlib.closing(sqlite3.connect(database)) as db, db:
                db.execute("UPDATE hosting_managed_domains SET suspended=1,generation=2,state='pending' WHERE domain='other.test'")
            with patch.object(m.php,'hosting_lock',side_effect=contextlib.nullcontext),patch.object(m,'ensure_certificate'),patch.object(m,'reload_nginx'),patch.object(m,'verify_route'):
                m.apply('other.test',2,42)
            with contextlib.closing(sqlite3.connect(database)) as db, db:
                db.execute("UPDATE hosting_managed_domains SET state='active' WHERE domain='other.test'")
            m.verify_all()
            self.assertEqual(m.load_record('other.test')['generation'],2)
            self.assertTrue(m.load_record('other.test')['current']['suspended'])
            self.assertEqual(m.load_record('native.test')['current'],routes[0])

    def test_retire_php_only_without_other_consumers(self):
        sibling=value('sibling.test',42,'sibling',mode='php')
        peer=value('peer.test',43,'public_html',mode='php')
        m.store_record('peer.test',dict(generation=1,current=peer,next=None,pending=False))
        suspended=value('sibling.test',42,'sibling',mode='php',suspended=True)
        for record in (dict(generation=1,current=sibling,next=None,pending=False),
                       dict(generation=2,current=sibling,next=suspended,pending=True),
                       dict(generation=2,current=suspended,next=sibling,pending=True)):
            m.store_record('sibling.test',record)
            with patch.object(m,'run') as command:
                m.retire_unused_php(42,'native.test');command.assert_not_called()
        m.remove(m.REGISTRY/'sibling.test')
        # A legacy consumer, even with only its TLS config present, prevents
        # stopping PHP. Account 43 is not a consumer of account 42's socket.
        legacy=m.php.NGINX_TLS_DIR/'legacy.test.conf'
        m.put(legacy,b'fastcgi_pass unix:/run/bluecloude-php-bcacct-42/fpm.sock;')
        with patch.object(m,'run') as command:
            m.retire_unused_php(42,'native.test');command.assert_not_called()
        m.remove(legacy)
        m.put(m.php.NGINX_HTTP_DIR/'peer.test.conf',m.render(peer)[0])
        service='bluecloude-php-account@bcacct-42.service'
        with patch.object(m,'run',side_effect=[b'',b'inactive',b'disabled']) as command:
            m.retire_unused_php(42,'native.test')
            self.assertEqual([x.args for x in command.call_args_list],[
                ('systemctl','disable','--now',service),
                ('systemctl','show','--property=ActiveState','--value',service),
                ('systemctl','show','--property=UnitFileState','--value',service)])
        with patch.object(m,'run',side_effect=[b'',b'active']):
            with self.assertRaisesRegex(ValueError,'did not become inactive'):
                m.retire_unused_php(42,'native.test')

    def test_retirement_failure_keeps_verified_route_pending(self):
        first=value(mode='php'); next_=value(mode='php',suspended=True)
        m.store_record('native.test',dict(generation=1,current=first,next=None,pending=False))
        for path,data in zip(m.php.vhost_paths('native.test'),m.render(first)):m.put(path,data)
        with patch.object(m,'desired_from_db',return_value=(next_,42)),patch.object(m.php,'hosting_lock',side_effect=contextlib.nullcontext),patch.object(m,'ensure_certificate'),patch.object(m,'reload_nginx'),patch.object(m,'verify_route'),patch.object(m,'retire_unused_php',side_effect=ValueError('cleanup failed')):
            with self.assertRaisesRegex(ValueError,'cleanup failed'):m.apply('native.test',2,42)
        self.assertTrue(m.load_record('native.test')['pending'])
        self.assertEqual(m.pair('native.test'),m.render(next_))
        with patch.object(m,'desired_from_db',return_value=(next_,42)),patch.object(m.php,'hosting_lock',side_effect=contextlib.nullcontext),patch.object(m,'ensure_certificate'),patch.object(m,'reload_nginx',side_effect=RuntimeError('reload failed')),patch.object(m,'verify_route',side_effect=ValueError('not verified')):
            with self.assertRaisesRegex(RuntimeError,'reload failed'):m.apply('native.test',2,42)
        self.assertTrue(m.load_record('native.test')['pending'])
        self.assertEqual(m.pair('native.test'),m.render(next_))
        with patch.object(m,'desired_from_db',return_value=(next_,42)),patch.object(m.php,'hosting_lock',side_effect=contextlib.nullcontext),patch.object(m,'ensure_certificate'),patch.object(m,'reload_nginx'),patch.object(m,'verify_route'),patch.object(m,'retire_unused_php') as cleanup:
            m.apply('native.test',2,42)
            cleanup.assert_called_once_with(42,'native.test')
        self.assertFalse(m.load_record('native.test')['pending'])

    def test_certificate_and_php_probe(self):
        m.ensure_certificate('native.test');m.ensure_certificate('native.test')
        route=value(mode='php')
        pair=m.render(route)
        for config in pair:
            self.assertIn(m.route_id(route).encode(),config)
            self.assertIn(b'fastcgi_pass unix:',config)
        self.assertNotEqual(m.route_id(route),m.route_id(value(mode='php',suspended=True)))

    def test_refuse_unknown_pair_and_root_overlap(self):
        first=value();m.store_record('native.test',dict(generation=1,current=first,next=None,pending=False))
        for path,data in zip(m.php.vhost_paths('native.test'),m.render(first)):m.put(path,data)
        with self.assertRaises(ValueError):m.check_conflicts(value('second.test',42,'public_html/nested'))
        m.check_conflicts(value('second.test',43,'public_html'))
        path=m.php.vhost_paths('native.test')[0];m.put(path,b'unknown operator configuration\n')
        with self.assertRaises(ValueError):m.inspect('native.test')
        with patch.object(m,'desired_from_db',return_value=(value(suspended=True),42)),patch.object(m.php,'hosting_lock',side_effect=contextlib.nullcontext):
            with self.assertRaises(ValueError):m.apply('native.test',2,42)
        self.assertEqual(path.read_bytes(),b'unknown operator configuration\n')

    @unittest.skipUnless(all(shutil.which(x) for x in ('nginx','curl','openssl')),'requires nginx, curl and openssl')
    def test_real_native_static_and_suspend_tls(self):
        os.chmod(self.base,0o755)
        p=pwd.getpwnam('nobody');uid,gid=p.pw_uid,p.pw_gid
        mount=self.base/'mount';root=mount/'bcacct-42'/'public_html';root.mkdir(parents=True)
        for name,content in {'index.html':'NATIVE HOME','style.css':'body { color: red; }','.env':'PRIVATE_SENTINEL','source.php':'SOURCE_SENTINEL','dump.sql':'PRIVATE_SENTINEL'}.items(): (root/name).write_text(content)
        (root/'escape.css').symlink_to(root/'.env')
        cert_dir=self.base/'certs'/'native.test';cert_dir.mkdir();cert,key=cert_dir/'cert.pem',cert_dir/'key.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=native.test','-addext','subjectAltName=DNS:native.test','-keyout',str(key),'-out',str(cert)],capture_output=True,check=True)
        os.chown(key,uid,gid);os.chmod(key,0o600)
        with socket.socket() as a,socket.socket() as b:
            a.bind(('127.0.0.1',0));b.bind(('127.0.0.1',0));port,tls_port=a.getsockname()[1],b.getsockname()[1]
        runtime=self.base/'runtime';runtime.mkdir();os.chown(runtime,uid,gid)
        conf=self.base/'nginx.conf'
        def request(path,tls):
            n=tls_port if tls else port;scheme='https' if tls else 'http'
            cmd=['curl','--noproxy','*','-sS','--max-time','2','--resolve',f'native.test:{n}:127.0.0.1','-w','\n%{http_code}']
            if tls:cmd+=['--cacert',str(cert)]
            out=subprocess.run(cmd+[f'{scheme}://native.test:{n}{path}'],capture_output=True,text=True,check=True).stdout
            body,code=out.rsplit('\n',1);return int(code),body
        for suspended in (False,True):
            with patch.object(m.php,'MOUNT_BASE',mount):http,tls=m.render(value(suspended=suspended))
            vhosts=(http+tls).decode().replace('127.0.0.1:8080',f'127.0.0.1:{port}').replace('127.0.0.1:8444',f'127.0.0.1:{tls_port}')
            conf.write_text(f'pid {runtime}/nginx.pid; error_log stderr; events {{ worker_connections 32; }} http {{ access_log off; client_body_temp_path {runtime}/client; proxy_temp_path {runtime}/proxy; fastcgi_temp_path {runtime}/fastcgi; uwsgi_temp_path {runtime}/uwsgi; scgi_temp_path {runtime}/scgi; {vhosts} }}')
            proc=subprocess.Popen(['nginx','-c',str(conf),'-g','daemon off;'],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,user=uid,group=gid,extra_groups=[])
            try:
                for _ in range(50):
                    if proc.poll() is not None:self.fail(proc.stderr.read().decode())
                    try:request(m.PROBE,False);break
                    except subprocess.CalledProcessError:time.sleep(.05)
                for secure in (False,True):
                    self.assertEqual(request(m.PROBE,secure)[0],204)
                    self.assertEqual(request('/',secure)[0],503 if suspended else 200)
                    if not suspended:
                        self.assertEqual(request('/style.css',secure)[0],200)
                        for path in ('/.env','/source.php','/dump.sql','/escape.css'):
                            code,body=request(path,secure);self.assertNotEqual(code,200);self.assertNotIn('SENTINEL',body)
            finally:proc.terminate();proc.communicate(timeout=5)

if __name__=='__main__':unittest.main(verbosity=2)
