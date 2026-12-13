#!/usr/bin/env python3
"""Independent root-only disposable directory and real Nginx regression tests.
No installed panel files, Linux accounts, systemd services or databases change.
Run sudo python3 -I -B tests/test-dynamic-security.py on Linux with nginx/curl/openssl.
"""
import importlib.util
import json
import os
import pathlib
import pwd
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]

def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "installer" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

PHP = load("enable-account-php")


def ports():
    with socket.socket() as a, socket.socket() as b:
        a.bind(("127.0.0.1", 0)); b.bind(("127.0.0.1", 0))
        return a.getsockname()[1], b.getsockname()[1]


class Templates(unittest.TestCase):
    def test_exact_vhost_pair_and_conflicts(self):
        with tempfile.TemporaryDirectory() as work:
            base = pathlib.Path(work)
            saved = PHP.NGINX_HTTP_DIR, PHP.NGINX_TLS_DIR, PHP.DOCS
            try:
                PHP.NGINX_HTTP_DIR, PHP.NGINX_TLS_DIR, PHP.DOCS = base/"http", base/"tls", base/"docs"
                for d in (PHP.NGINX_HTTP_DIR, PHP.NGINX_TLS_DIR, PHP.DOCS): d.mkdir()
                args = ("bcacct-42", "demo.test", pathlib.Path("/home/bcacct-42"), PHP.MOUNT_BASE/"bcacct-42", "public_html")
                paths = PHP.vhost_paths("demo.test")
                for path, data in zip(paths, PHP.render_vhosts(*args, legacy=True)): path.write_bytes(data)
                self.assertEqual(PHP.dynamic_vhost("demo.test"), ("bcacct-42", "public_html", False))
                with self.assertRaises(ValueError): PHP.dynamic_vhost("demo.test", require_hardened=True)
                for path, data in zip(paths, PHP.render_vhosts(*args)): path.write_bytes(data)
                self.assertEqual(PHP.dynamic_vhost("demo.test", require_hardened=True), ("bcacct-42", "public_html", True))
                with self.assertRaises(ValueError): PHP.check_root_conflicts("bcacct-42", "other.test", "public_html/sub")
                PHP.check_root_conflicts("bcacct-42", "other.test", "public_html2")
                PHP.check_root_conflicts("bcacct-43", "other.test", "public_html")
                paths[0].write_text("static\n")
                with self.assertRaises(ValueError): PHP.dynamic_vhost("demo.test")
                paths[0].write_bytes(PHP.render_vhosts(*args)[0]); paths[1].write_bytes(paths[1].read_bytes()+b"# unknown\n")
                with self.assertRaises(ValueError): PHP.dynamic_vhost("demo.test")
            finally:
                PHP.NGINX_HTTP_DIR, PHP.NGINX_TLS_DIR, PHP.DOCS = saved

    def test_root_validation(self):
        for valid in ("public_html", "sub.domain.test", "apps/web/public"):
            self.assertTrue(PHP.valid_rel_root(valid))
        for invalid in ("../etc", "/etc", "foo/../bar", ".logs", "foo\n", "foo//bar", "foo;bar"):
            self.assertFalse(PHP.valid_rel_root(invalid), invalid)


@unittest.skipUnless(os.geteuid() == 0, "requires root for disposable UID/chroot test")
class TenantBoundary(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bc-security-")
        self.addCleanup(self.temp.cleanup)
        self.base = pathlib.Path(self.temp.name)
        self.uid = pwd.getpwnam("nobody").pw_uid
        self.gid = pwd.getpwnam("nobody").pw_gid
        self.home = self.base/"home"
        self.home.mkdir(mode=0o750)
        os.chown(self.home, 0, self.gid)
        os.chmod(self.home, 0o750)
        self.outside = self.base/"outside"
        self.outside.mkdir(mode=0o755)
        (self.outside/"sentinel.txt").write_text("OUTSIDE_SENTINEL")

    def test_root_directory_handles_never_change_existing_external_paths(self):
        before = self.outside.stat()
        (self.home/"bad").symlink_to(self.outside, target_is_directory=True)
        with self.assertRaises(OSError): PHP.ensure_tenant_directory(self.home,"bad",self.uid,self.gid)
        PHP.ensure_tenant_directory(self.home,"apps/web/public",self.uid,self.gid)
        for part in ("apps", "apps/web", "apps/web/public"):
            st=(self.home/part).stat();self.assertEqual((st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)),(self.uid,self.gid,0o750))
        (self.home/"apps"/"escape").symlink_to(self.outside, target_is_directory=True)
        with self.assertRaises(ValueError): PHP.ensure_tenant_directory(self.home,"apps/escape/nested",self.uid,self.gid)
        (self.home/".logs").symlink_to(self.outside, target_is_directory=True)
        with self.assertRaises(OSError): PHP.ensure_tenant_directory(self.home,".logs",self.uid,self.gid)
        after=self.outside.stat()
        self.assertEqual((before.st_uid,before.st_gid,before.st_mode),(after.st_uid,after.st_gid,after.st_mode))
        self.assertFalse((self.outside/"nested").exists())

    def worker(self, action, req):
        code = '''import runpy,sys,pathlib,json,os
m=runpy.run_path(sys.argv[1]); action=sys.argv[5]; home,lock=m['enter_account_home'](pathlib.Path(sys.argv[2]),int(sys.argv[3]),int(sys.argv[4]),prepare=action!='op_usage'); req=json.loads(sys.argv[6]); assert os.geteuid()==int(sys.argv[3]); assert os.getcwd()=='/'; assert not os.path.exists(sys.argv[2]); assert not os.path.exists('/etc/passwd');
if action in ('op_create','op_mkdir','op_copy','op_compress','op_extract'): m[action](home,req,64,10000)
elif action in ('op_list_trash','op_usage'): m[action](home)
else: m[action](home,req)
'''
        proc=subprocess.run([sys.executable,"-I","-B","-c",code,str(ROOT/"installer/home-files-request.py"),str(self.home),str(self.uid),str(self.gid),action,json.dumps(req)],capture_output=True,check=True,timeout=10)
        header,_,body=proc.stdout.partition(b"\n")
        return json.loads(header),body

    def test_top_level_document_root_requires_domain_provisioning(self):
        # Match the real protected account-home boundary rather than a mock
        # filesystem that would incorrectly allow a tenant's top-level mkdir.
        before = self.home.stat()
        result, _ = self.worker("op_mkdir", {"path": "qa-web-fixture"})
        self.assertEqual(result, {"status": "error", "error": "protected_path"})
        self.assertFalse((self.home / "qa-web-fixture").exists())
        self.assertEqual(self.worker("op_create", {"path": "public_html/old.html", "content": "OLD"})[0]["status"], "ok")
        # The real native domain worker invokes this validated helper.
        PHP.ensure_tenant_directory(self.home, "qa-web-fixture", self.uid, self.gid)
        root = self.home / "qa-web-fixture"
        st = root.stat()
        self.assertEqual((st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)), (self.uid, self.gid, 0o750))
        self.assertEqual(self.worker("op_mkdir", {"path": "qa-web-fixture/nested"})[0]["status"], "ok")
        self.assertEqual(self.worker("op_create", {"path": "qa-web-fixture/new.html", "content": "NEW"})[0]["status"], "ok")
        self.assertEqual((root / "new.html").read_text(), "NEW")
        self.assertEqual((self.home / "public_html/old.html").read_text(), "OLD")
        after = self.home.stat()
        self.assertEqual((before.st_uid, before.st_gid, before.st_mode), (after.st_uid, after.st_gid, after.st_mode))

    def test_usage_readonly_inside_tenant_root(self):
        (self.home/'escape').symlink_to(self.outside, target_is_directory=True)
        result,_ = self.worker('op_usage',{})
        self.assertEqual((result['status'],result['logical_bytes'],result['inodes_used']),('ok',0,2))
        self.assertFalse((self.home/'public_html').exists())
        self.assertFalse((self.home/'.bluecloude-trash').exists())

    def test_chroot_file_operations_and_zip(self):
        result,_=self.worker("op_list",{"path":""})
        self.assertEqual(result["home"],str(self.home))
        self.assertEqual(self.worker("op_create",{"path":"public_html/.env","content":"TEST=1"})[0]["status"],"ok")
        self.assertEqual(stat.S_IMODE((self.home/"public_html/.env").stat().st_mode),0o600)
        result,body=self.worker("op_read",{"path":"public_html/.env"})
        self.assertEqual((result["status"],body),("ok",b"TEST=1"))
        z=self.home/"public_html/input.zip"
        with zipfile.ZipFile(z,"w",compression=zipfile.ZIP_DEFLATED) as archive: archive.writestr("test/hello.txt","ZIP OK")
        os.chown(z,self.uid,self.gid)
        self.assertEqual(self.worker("op_extract",{"path":"public_html/input.zip","destination":"public_html"})[0]["status"],"ok")
        self.assertEqual((self.home/"public_html/test/hello.txt").read_text(),"ZIP OK")
        self.assertEqual(self.worker("op_compress",{"paths":["public_html/test"],"destination":"public_html/out.zip"})[0]["status"],"ok")
        self.assertEqual(self.worker("op_trash",{"paths":["public_html/out.zip"]})[0]["status"],"ok")
        result,_=self.worker("op_list_trash",{})
        self.assertEqual(self.worker("op_restore_trash",{"trash_id":result["items"][0]["id"]})[0]["status"],"ok")
        (self.home/"public_html/escape.txt").symlink_to(self.outside/"sentinel.txt")
        result,_=self.worker("op_read",{"path":"public_html/escape.txt"})
        self.assertEqual(result["error"],"symlink_denied")
        self.assertEqual(self.worker("op_read",{"path":"../outside/sentinel.txt"})[0]["error"],"invalid_path")

    def test_real_nginx_http_tls_no_symlink_or_php_source(self):
        if not all(shutil.which(x) for x in ("nginx","openssl","curl")):
            self.skipTest("nginx/openssl/curl required")
        os.chmod(self.base,0o755)
        mount=self.base/"mount"; root=mount/"public_html";root.mkdir(parents=True)
        for name,content in {"index.html":"HOME", "app.php":"<?php /* SOURCE_SENTINEL */ ?>", "config.PHP":"SOURCE_SENTINEL", "config.php.bak":"SOURCE_SENTINEL", ".env":"SECRET_SENTINEL", "style.css":"body { color: red; }"}.items(): (root/name).write_text(content)
        (root/"escape.txt").symlink_to(self.outside/"sentinel.txt")
        cert_dir=self.base/"certs"/"demo.test";cert_dir.mkdir(parents=True)
        cert,key=cert_dir/"cert.pem",cert_dir/"key.pem"
        subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=demo.test","-addext","subjectAltName=DNS:demo.test","-keyout",str(key),"-out",str(cert)],capture_output=True,check=True)
        os.chown(key,self.uid,self.gid);os.chmod(key,0o600)
        port,tls_port=ports()
        old_cert_dir=PHP.TLS_CERT_DIR
        PHP.TLS_CERT_DIR=cert_dir.parent
        try: http,tls=PHP.render_vhosts("bcacct-42","demo.test",self.home,mount,"public_html")
        finally: PHP.TLS_CERT_DIR=old_cert_dir
        runtime=self.base/"runtime";runtime.mkdir();os.chown(runtime,self.uid,self.gid)
        vhosts=(http+tls).decode().replace("127.0.0.1:8080",f"127.0.0.1:{port}").replace("127.0.0.1:8444",f"127.0.0.1:{tls_port}").replace("/run/bluecloude-php-bcacct-42/fpm.sock",str(runtime/"absent.sock"))
        config=self.base/"nginx.conf"
        config.write_text(f"pid {runtime}/nginx.pid; error_log stderr; events {{ worker_connections 32; }} http {{ access_log off; client_body_temp_path {runtime}/client; proxy_temp_path {runtime}/proxy; fastcgi_temp_path {runtime}/fastcgi; uwsgi_temp_path {runtime}/uwsgi; scgi_temp_path {runtime}/scgi; {vhosts} }}")
        proc=subprocess.Popen(["nginx","-c",str(config),"-g","daemon off;"],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,user=self.uid,group=self.gid,extra_groups=[])
        try:
            def request(path,secure):
                p=tls_port if secure else port;scheme="https" if secure else "http"
                args=["curl","--noproxy","*","-sS","--max-time","2","--resolve",f"demo.test:{p}:127.0.0.1","-w","\n%{http_code}\n%{content_type}"]
                if secure:args += ["--cacert",str(cert)]
                out=subprocess.run(args+[f"{scheme}://demo.test:{p}{path}"],capture_output=True,text=True,check=True).stdout
                body,code,mime=out.rsplit("\n",2);return int(code),mime,body
            for _ in range(50):
                if proc.poll() is not None: self.fail(proc.stderr.read().decode())
                try: request("/__bluecloude_runtime_check",False);break
                except subprocess.CalledProcessError:time.sleep(.05)
            for secure in (False,True):
                self.assertEqual(request("/__bluecloude_runtime_check",secure)[0],204)
                self.assertEqual(request("/style.css",secure)[:2],(200,"text/css"))
                for path in ("/.env","/config.PHP","/config.php.bak"):
                    code,_,body=request(path,secure);self.assertEqual(code,404);self.assertNotIn("SENTINEL",body)
                code,_,body=request("/app.php",secure);self.assertEqual(code,502);self.assertNotIn("SOURCE_SENTINEL",body)
                code,_,body=request("/escape.txt",secure);self.assertNotIn("OUTSIDE_SENTINEL",body);self.assertNotEqual(code,200)
        finally:
            proc.terminate();proc.communicate(timeout=5)

if __name__ == "__main__": unittest.main(verbosity=2)
