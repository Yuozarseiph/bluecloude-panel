#!/usr/bin/env bash
# Actual installed API + agent + SQLite + real Chromium. No fake service.
set -Eeuo pipefail
[[ $EUID != 0 && -t 0 ]] || { echo 'Run interactively as the regular SSH user.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
qa_shared=${BLUECLOUDE_QA_SOCKET+x}
qa_socket=${BLUECLOUDE_QA_SOCKET-}
unset BLUECLOUDE_QA_SOCKET
prepare_only=0
if [[ $# == 1 && $1 == --prepare-only ]]; then prepare_only=1; elif [[ $# != 0 ]]; then echo 'Usage: bash tests/test-auth-live.sh [--prepare-only]' >&2; exit 1; fi
[[ $(cat /etc/hosting-panel/phase0-installed) == 0.7.0 ]]
if [[ -f /opt/hosting-panel/current/build-manifest/git-commit ]]; then
    deployed=$(cat /opt/hosting-panel/current/build-manifest/git-commit)
    [[ $deployed =~ ^[0-9a-f]{40}$ ]] || { echo 'Invalid deployed Git revision.' >&2; exit 1; }
    if [[ $(git rev-parse HEAD) != "$deployed" ]]; then
        checkout=$(mktemp -d)
        git worktree add --detach "$checkout" "$deployed"
        trap 'git worktree remove --force "$checkout"' EXIT
        if [[ $qa_shared == x ]]; then
            BLUECLOUDE_QA_SOCKET="$qa_socket" bash "$checkout/tests/test-auth-live.sh" "$@"
        else
            bash "$checkout/tests/test-auth-live.sh" "$@"
        fi
        exit $?
    fi
fi
if [[ $prepare_only == 0 ]]; then
    python3 tests/test-release-consistency.py
    sudo bash tests/test-vm.sh
fi
port=$(cat /etc/hosting-panel/port)
[[ $port =~ ^[0-9]{4,5}$ ]]
cert=/etc/hosting-panel/tls/cert.pem
work=$(mktemp -d)
credential_dir=''
trap 'rm -rf -- "$work"; if [[ -n $credential_dir ]]; then rm -rf -- "$credential_dir"; fi' EXIT
# A password file is needed only for the isolated Playwright worker. Keep it
# in a private tmpfs directory; never write credentials to the checkout.

if [[ -f /opt/hosting-panel/current/build-manifest/git-commit ]]; then
    [[ $(git rev-parse HEAD) == "$(cat /opt/hosting-panel/current/build-manifest/git-commit)" ]] || { echo 'Checkout differs from deployed commit.' >&2; exit 1; }
fi
mkdir "$work/source"
git archive --format=tar HEAD | tar -xf - -C "$work/source"
cd "$work/source"
source installer/prepare-node.sh "$work"
(cd panel-ui && npm ci --no-audit --no-fund && bash ../tests/prepare-browser.sh)
if [[ $prepare_only == 1 ]]; then exit 0; fi
(cd panel-ui && npm test)
sudo -v
credential_dir=$(mktemp -d /dev/shm/bluecloude-e2e.XXXXXXXX)
[[ $(stat -f -c %T "$credential_dir") == tmpfs ]] || { echo 'Private tmpfs required for credentials.' >&2; exit 1; }
# The private file contains real credentials only during this interactive test.
# Neither credentials nor session tokens are printed or passed as CLI arguments.
qa_env=()
if [[ $qa_shared == x ]]; then qa_env=("BLUECLOUDE_QA_SOCKET=$qa_socket"); fi
/usr/bin/env "${qa_env[@]}" python3 - "$port" "$cert" "$credential_dir/credentials.json" <<'PY'
import concurrent.futures, runpy, http.client, json, os, ssl, subprocess, sys, time, secrets, io, zipfile, base64
port, cert, credential_file = sys.argv[1:]
port = int(port)
origin = f'https://127.0.0.1:{port}'
ctx = ssl.create_default_context(cafile=cert)
def call(method, path, body=None, cookie=None, csrf=None, origin_header=None):
    conn = http.client.HTTPSConnection('127.0.0.1', port, context=ctx, timeout=115 if path.startswith(('admin/preview-sites/','account/files','admin/hosting/account','admin/hosting/package','admin/hosting/domains','account/domains')) else 10)
    headers = {'Accept':'application/json'}
    if body is not None:
        if isinstance(body, bytes): headers['Content-Type'] = 'application/zip'
        else:
            body = json.dumps(body).encode()
            headers['Content-Type'] = 'application/json'
        headers['Origin'] = origin if origin_header is None else origin_header
    if cookie: headers['Cookie'] = cookie
    if csrf: headers['X-CSRF-Token'] = csrf
    try:
        conn.request(method, '/api/v1/'+path, body=body, headers=headers)
        response = conn.getresponse()
        raw = response.read(2*1024*1024)
        return response.status, json.loads(raw), response.getheader('Set-Cookie')
    finally: conn.close()
def expect(response, status, label):
    if response[0] != status:
        raise SystemExit(f'FAIL: {label}: HTTP {response[0]}, expected {status}')
    print(f'PASS: {label} (HTTP {status})', flush=True)
    return response
expect(call('GET','agent/ping'),401,'anonymous agent access denied')
shared = 'BLUECLOUDE_QA_SOCKET' in os.environ
read_credentials = runpy.run_path('tests/qa_credentials.py')['credentials']
for attempt in range(1 if shared else 2):
    try:
        login, password = read_credentials()
    except ValueError:
        print('Administrator username/password required.', flush=True)
        continue
    expect(call('POST','auth/login',{'login':login,'password':password},origin_header='https://invalid.example'),403,'foreign origin denied')
    r = call('POST','auth/login',{'login':login,'password':password})
    for wait_attempt in range(5):
        if r[0] != 429:
            break
        print('QA login rate limited; waiting 60 seconds (bounded retry).', flush=True)
        time.sleep(60)
        r = call('POST','auth/login',{'login':login,'password':password})
    if r[0] == 200:
        break
    if r[0] != 401:
        expect(r,200,'real administrator login')
    print('Administrator login rejected; check username and password.', flush=True)
else:
    raise SystemExit('FAIL: administrator login not verified (no credentials recorded).')
r = expect(r,200,'real administrator login')
header = r[2] or ''
assert header.startswith('__Host-bluecloude_session=') and all(x in header.lower() for x in ('secure','httponly','samesite=lax','path=/'))
cookie = header.split(';',1)[0]
try:
    r = expect(call('GET','auth/session',cookie=cookie),200,'read active session')
    assert r[1]['role']=='admin' and r[1]['login']==login.lower()
    csrf=r[1]['csrf_token']
    r=expect(call('GET','agent/ping',cookie=cookie),200,'real privileged agent connection')
    assert r[1]['status']=='ok' and r[1]['agent_version']=='0.2.0'
    expect(call('GET','admin/users'),401,'anonymous users denied')
    expect(call('GET','admin/preview-sites'),401,'anonymous preview inventory denied')
    sites=expect(call('GET','admin/preview-sites',cookie=cookie),200,'read actual preview inventory')[1]
    assert sites['listener']=='127.0.0.1:8080' and isinstance(sites['sites'],list)
    print('Configured preview domains:', ', '.join(s['domain'] for s in sites['sites']) or '(none)',flush=True)
    m=expect(call('GET','admin/metrics',cookie=cookie),200,'real Linux metrics')[1]
    assert 0<=m['cpu_percent']<=100 and 0<=m['memory_available']<=m['memory_total'] and 0<m['disk_total'] and 0<=m['disk_available']<=m['disk_total'] and m['hostname']
    expect(call('GET','account/statistics'),401,'anonymous runtime statistics denied')
    runtime=expect(call('GET','admin/hosting/statistics',cookie=cookie),200,'read actual runtime statistics')[1]
    assert runtime['scope']=='php_preview_per_site' and runtime['sampled_at']
    active=[x for x in runtime['sites'] if x['state']=='active']
    assert active, 'Expected at least one active PHP runtime sample'
    for x in active:
        m=x['metrics']; assert m['cpu_percent']>=0 and m['sample_ms']>=200 and m['cpu_limit_percent']==50 and m['memory_bytes']>0 and m['memory_limit_bytes']==134217728 and 0<m['tasks']<=8 and m['task_limit']==8
        assert m['cpu_throttled_periods']>=0 and m['memory_oom_kills']>=0 and m['task_limit_hits']>=0
        if 'io' in m: assert m['io']['sample_ms']>=200 and all(m['io'][k]>=0 for k in ('read_bytes_per_second','write_bytes_per_second','read_ops_per_second','write_ops_per_second'))
    assert all('metrics' not in x for x in runtime['sites'] if x['state']!='active')
    fixture='qa-'+secrets.token_hex(6)
    fixture_password=secrets.token_urlsafe(32)
    data={'login':fixture,'role':'user','password':fixture_password}
    expect(call('POST','admin/users/create',data,cookie=cookie),403,'missing CSRF denied')
    uid=expect(call('POST','admin/users/create',data,cookie=cookie,csrf=csrf),201,'create real test user')[1]['id']
    assigned_domain=None
    hosting_account=False
    package_name='qa-package-'+secrets.token_hex(4)
    package_created=False
    runtime_fixture=None
    runtime_enabled=False
    try:
        expect(call('POST','auth/login',{'login':fixture,'password':'incorrect synthetic test password'}),401,'incorrect password denied')
        u=expect(call('POST','auth/login',{'login':fixture,'password':fixture_password}),200,'real normal-user login')
        uc=u[2].split(';',1)[0]
        us=expect(call('GET','auth/session',cookie=uc),200,'normal-user session')[1]
        assert us['role']=='user'
        for path in ('admin/users','admin/audit','admin/metrics','admin/preview-sites','agent/ping'):
            expect(call('GET',path,cookie=uc),403,'normal user denied '+path)
        expect(call('POST','admin/users/update',{'id':uid,'role':'admin','enabled':True},cookie=uc,csrf=us['csrf_token']),403,'role escalation denied')
        expect(call('GET','account/sites'),401,'anonymous personal hosting denied')
        expect(call('GET','admin/hosting',cookie=uc),403,'normal user denied global hosting management')
        expect(call('GET','admin/hosting/statistics',cookie=uc),403,'normal user denied global runtime statistics')
        empty_stats=expect(call('GET','account/statistics',cookie=uc),200,'new user has empty runtime statistics')[1]
        assert empty_stats['sites']==[]
        empty=expect(call('GET','account/sites',cookie=uc),200,'new user has own hosting view')[1]
        assert empty['sites']==[] and empty['owners']==[] and empty['accounts']==[]
        expect(call('POST','admin/hosting/account',{'login':fixture,'max_sites':1},cookie=uc,csrf=us['csrf_token']),403,'user cannot grant hosting quota')
        expect(call('POST','admin/hosting/account',{'login':fixture,'max_sites':1},cookie=cookie),403,'hosting quota requires CSRF')
        expect(call('POST','admin/hosting/account',{'login':fixture,'max_sites':1},cookie=cookie,csrf=csrf),200,'configure hosting account')
        hosting_account=True
        expect(call('POST','admin/hosting/package',{'name':package_name,'max_sites':1},cookie=uc,csrf=us['csrf_token']),403,'user cannot manage hosting packages')
        expect(call('POST','admin/hosting/package',{'name':package_name,'max_sites':1},cookie=cookie),403,'package requires CSRF')
        expect(call('POST','admin/hosting/package',{'name':package_name,'max_sites':1},cookie=cookie,csrf=csrf),200,'create reusable hosting package')
        package_created=True
        expect(call('POST','admin/hosting/account',{'login':fixture,'package_name':package_name},cookie=cookie,csrf=csrf),200,'attach hosting package')
        expect(call('POST','admin/hosting/package/delete',{'name':package_name},cookie=cookie,csrf=csrf),409,'attached package cannot be deleted')
        all_hosts=expect(call('GET','admin/hosting',cookie=cookie),200,'admin hosting inventory')[1]
        owned={x['domain'] for x in all_hosts['owners']}
        # Create a unique fixture, never enable PHP on an operator/customer site.
        qa_domain='qa-runtime-'+secrets.token_hex(4)+'.test'
        expect(call('POST','admin/preview-sites/create',{'domain':qa_domain},cookie=cookie,csrf=csrf),201,'create isolated PHP QA site')
        runtime_fixture=qa_domain
        files_path='admin/preview-sites/files?domain='+qa_domain
        publish_path='admin/preview-sites/publish?domain='+qa_domain
        restore_path='admin/preview-sites/restore?domain='+qa_domain
        def zip_data(entries):
            b=io.BytesIO()
            with zipfile.ZipFile(b,'w',compression=zipfile.ZIP_DEFLATED) as z:
                for name,body in entries: z.writestr(name,body)
            return b.getvalue()
        def web(path):
            return subprocess.check_output(['curl','--noproxy','*','-fsS','--max-time','5','-H','Host: '+qa_domain,'http://127.0.0.1:8080'+path])
        original=web('/')
        html=b'<!doctype html><link rel="stylesheet" href="assets/site.css"><h1>BlueCloude ZIP fixture</h1><script src="assets/app.js"></script>'
        css=b'body{color:red}'
        js=b'console.log("BlueCloude QA")'
        archive=zip_data([('index.html',html),('assets/site.css',css),('assets/app.js',js)])
        expect(call('GET',files_path),401,'anonymous static files denied')
        expect(call('GET',files_path,cookie=uc),403,'normal user denied static files')
        expect(call('POST',publish_path,archive,cookie=uc,csrf=us['csrf_token']),403,'normal user denied publishing')
        expect(call('POST',publish_path,archive,cookie=cookie),403,'static publishing requires CSRF')
        initial=expect(call('GET',files_path,cookie=cookie),200,'read actual static manifest')[1]
        assert len(initial['files'])==1 and not initial['backup_available']
        expect(call('POST',publish_path,zip_data([('index.html',html),('../escape.txt',b'x')]),cookie=cookie,csrf=csrf),400,'reject ZIP traversal')
        expect(call('POST',publish_path,zip_data([('index.html',html),('index.php',b'<?php echo 1;')]),cookie=cookie,csrf=csrf),400,'reject arbitrary PHP upload')
        assert web('/')==original
        published=expect(call('POST',publish_path,archive,cookie=cookie,csrf=csrf),200,'publish real ZIP website')[1]
        assert published['backup_available'] and len(published['files'])==3 and published['total_bytes']==len(html)+len(css)+len(js)
        assert web('/')==html and web('/assets/site.css')==css and web('/assets/app.js')==js
        expect(call('POST',restore_path,b'',cookie=cookie),403,'static restore requires CSRF')
        expect(call('POST',restore_path,b'',cookie=cookie,csrf=csrf),200,'restore previous static website')
        assert web('/')==original
        expect(call('POST',restore_path,b'',cookie=cookie,csrf=csrf),200,'restore uploaded version')
        assert web('/')==html and web('/assets/site.css')==css
        expect(call('POST',restore_path,b'',cookie=cookie,csrf=csrf),200,'leave original QA page active')
        assert web('/')==original
        edit_path='admin/preview-sites/edit?domain='+qa_domain
        read_path='admin/preview-sites/read?domain='+qa_domain
        m=expect(call('GET',files_path,cookie=cookie),200,'file manager initial revision')[1]
        def cmd(action,path,**extra): return dict(action=action,path=path,revision=m['revision'],**extra)
        expect(call('POST',edit_path,cmd('mkdir','assets'),cookie=cookie),403,'file operations require CSRF')
        expect(call('POST',edit_path,cmd('mkdir','assets'),cookie=uc,csrf=us['csrf_token']),403,'normal user denied file edits')
        expect(call('POST',read_path,cmd('read','index.html'),cookie=uc,csrf=us['csrf_token']),403,'normal user denied file download')
        expect(call('POST',read_path,cmd('read','index.html')),401,'anonymous file download denied')
        initial_revision=m['revision']
        downloaded=expect(call('POST',read_path,cmd('read','index.html'),cookie=cookie,csrf=csrf),200,'download existing website file')[1]
        assert base64.b64decode(downloaded['content'])==original
        m=expect(call('POST',edit_path,cmd('mkdir','assets'),cookie=cookie,csrf=csrf),200,'create real website folder')[1]
        assert 'assets' in m['directories']
        expect(call('POST',edit_path,dict(action='mkdir',path='stale',revision=initial_revision),cookie=cookie,csrf=csrf),409,'stale file revision denied')
        expect(call('POST',edit_path,cmd('create','../escape.txt',content=''),cookie=cookie,csrf=csrf),400,'reject traversal in file manager')
        expect(call('POST',edit_path,cmd('create','assets/test.php',content=''),cookie=cookie,csrf=csrf),400,'reject PHP in file manager')
        m=expect(call('POST',edit_path,cmd('create','assets/.env',content='S0VZPWR1bW15'),cookie=cookie,csrf=csrf),200,'create private environment file')[1]
        got=expect(call('POST',read_path,cmd('read','assets/.env'),cookie=cookie,csrf=csrf),200,'read private environment file')[1]
        assert base64.b64decode(got['content'])==b'KEY=dummy'
        expect(call('POST',edit_path,cmd('move','assets/.env',destination='assets/exposed.txt'),cookie=cookie,csrf=csrf),400,'reject publishing private file by rename')
        preview_cert = os.path.join(os.path.dirname(credential_file), 'qa-preview.pem')
        with open(preview_cert, 'wb') as pem:
            subprocess.run(['sudo','cat',f'/etc/hosting-panel/preview-tls/{qa_domain}/cert.pem'],stdout=pem,check=True)
        for route in ('/assets/.env','/assets/%2eenv'):
            for scheme,preview_port in [('http',8080),('https',8444)]:
                args=['curl','--noproxy','*','-sS','--max-time','5','-o','/dev/null','-w','%{http_code}','--resolve',f'{qa_domain}:{preview_port}:127.0.0.1']
                if scheme=='https': args+=['--cacert',preview_cert]
                assert subprocess.check_output(args+[f'{scheme}://{qa_domain}:{preview_port}{route}'])==b'404'
        m=expect(call('POST',edit_path,cmd('create','assets/.htaccess',content=base64.b64encode(b'RewriteEngine On').decode()),cookie=cookie,csrf=csrf),200,'store Apache metadata without executing it')[1]
        hidden=expect(call('POST',read_path,cmd('read','assets/.htaccess'),cookie=cookie,csrf=csrf),200,'read hidden configuration via authenticated file API')[1]
        assert base64.b64decode(hidden['content'])==b'RewriteEngine On'
        assert subprocess.check_output(['curl','--noproxy','*','-sS','--max-time','5','-o','/dev/null','-w','%{http_code}','-H','Host: '+qa_domain,'http://127.0.0.1:8080/assets/.htaccess'])==b'404'
        content=b'body{color:purple}'
        m=expect(call('POST',edit_path,cmd('create','assets/custom.css',content=base64.b64encode(content).decode()),cookie=cookie,csrf=csrf),200,'upload individual website file')[1]
        assert web('/assets/custom.css')==content
        m=expect(call('POST',edit_path,cmd('replace','assets/custom.css',content='Ym9keXtjb2xvcjpibHVlfQ=='),cookie=cookie,csrf=csrf),200,'edit individual file')[1]
        assert web('/assets/custom.css')==b'body{color:blue}'
        m=expect(call('POST',edit_path,cmd('copy','assets/custom.css',destination='assets/copy.css'),cookie=cookie,csrf=csrf),200,'copy file')[1]
        m=expect(call('POST',edit_path,cmd('move','assets/copy.css',destination='assets/renamed.css'),cookie=cookie,csrf=csrf),200,'rename file')[1]
        assert web('/assets/renamed.css')==b'body{color:blue}'
        batch=dict(action='batch',revision=m['revision'],commands=[dict(action='create',path='assets/one.txt',content='MQ=='),dict(action='create',path='assets/two.txt',content='Mg==')])
        m=expect(call('POST',edit_path,batch,cookie=cookie,csrf=csrf),200,'atomic multi-file creation')[1]
        bad=dict(action='batch',revision=m['revision'],commands=[dict(action='delete',path='assets/one.txt'),dict(action='create',path='../escape.txt',content='')])
        expect(call('POST',edit_path,bad,cookie=cookie,csrf=csrf),400,'reject entire invalid batch')
        assert web('/assets/one.txt')==b'1' and web('/assets/two.txt')==b'2'
        out=expect(call('POST',read_path,dict(action='archive',paths=['assets'],revision=m['revision']),cookie=cookie,csrf=csrf),200,'download folder as ZIP')[1]
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(out['content']))) as z:
            assert z.read('assets/one.txt')==b'1' and 'index.html' not in z.namelist()
        fragment=io.BytesIO()
        with zipfile.ZipFile(fragment,'w') as z: z.writestr('third.txt','3')
        m=expect(call('POST',edit_path,cmd('extract','assets',content=base64.b64encode(fragment.getvalue()).decode()),cookie=cookie,csrf=csrf),200,'extract ZIP into folder')[1]
        assert web('/assets/third.txt')==b'3'
        m=expect(call('POST',edit_path,cmd('delete','assets'),cookie=cookie,csrf=csrf),200,'delete folder and contents')[1]
        assert not m['directories'] and len(m['files'])==1 and web('/')==original
        m=expect(call('POST',restore_path,b'',cookie=cookie,csrf=csrf),200,'restore deleted folder from previous version')[1]
        assert web('/assets/renamed.css')==b'body{color:blue}'
        expect(call('POST',restore_path,b'',cookie=cookie,csrf=csrf),200,'return QA to original page')
        assert web('/')==original

        subprocess.run(['sudo','bash','installer/provision-php-preview.sh','enable',runtime_fixture],check=True)
        runtime_enabled=True
        subprocess.run(['sudo','bash','tests/test-php-live.sh','--require-peer'],check=True)
        qa_sites=[qa_domain]+[x['domain'] for x in all_hosts['sites'] if x['domain'].startswith('qa-') and x['domain'] not in owned and x['domain']!=qa_domain]
        assigned_domain=qa_domain
        expect(call('POST','admin/hosting/assign',{'domain':assigned_domain,'user_id':uid},cookie=cookie),403,'ownership change requires CSRF')
        expect(call('POST','admin/hosting/assign',{'domain':assigned_domain,'user_id':uid},cookie=cookie,csrf=csrf),200,'assign existing website')
        plan_path='admin/hosting/plan'
        plan_request={'user_id':uid,'primary_domain':qa_domain}
        expect(call('POST',plan_path,plan_request,cookie=uc,csrf=us['csrf_token']),403,'tenant cannot plan an account layout')
        expect(call('POST',plan_path,plan_request,cookie=cookie),403,'hosting layout plan requires CSRF')
        proposed=expect(call('POST',plan_path,plan_request,cookie=cookie,csrf=csrf),200,'plan the assigned hosting account layout')[1]
        assert proposed['user_id']==uid and proposed['primary_domain']==qa_domain
        assert proposed['home']==f'/home/bcacct-{uid}' and proposed['relative_roots']=={qa_domain:'public_html'}
        expect(call('POST',plan_path,dict(plan_request,relative_roots={qa_domain:'../outside'}),cookie=cookie,csrf=csrf),400,'reject unsafe document root')
        layout_path='admin/hosting/layout'
        layout_query=f'{layout_path}?user_id={uid}'
        expect(call('GET',layout_query,cookie=cookie),404,'layout absent before confirmation')
        expect(call('POST',layout_path,plan_request,cookie=cookie),403,'layout save requires CSRF')
        expect(call('POST',layout_path,plan_request,cookie=uc,csrf=us['csrf_token']),403,'tenant cannot save an account layout')
        saved=expect(call('POST',layout_path,plan_request,cookie=cookie,csrf=csrf),200,'persist hosting layout')[1]
        assert saved == expect(call('GET',layout_query,cookie=cookie),200,'read saved hosting layout')[1]
        tenant_files='account/files?domain='+qa_domain
        tenant_edit='account/files/edit?domain='+qa_domain
        tenant_read='account/files/read?domain='+qa_domain
        tenant_publish='account/files/publish?domain='+qa_domain
        expect(call('GET',tenant_files),401,'anonymous tenant files denied')
        expect(call('GET','account/files?domain='+active[0]['domain'],cookie=uc),403,'tenant cannot list administrator files')
        expect(call('POST','account/files/read?domain='+active[0]['domain'],{'action':'read','path':'index.html','revision':'0'*64},cookie=uc,csrf=us['csrf_token']),403,'tenant cannot read administrator files')
        expect(call('POST','account/files/edit?domain='+active[0]['domain'],{'action':'mkdir','path':'forbidden','revision':'0'*64},cookie=uc,csrf=us['csrf_token']),403,'tenant cannot edit administrator files')
        expect(call('POST',tenant_publish,archive,cookie=uc),403,'tenant publication requires CSRF')
        tm=expect(call('POST',tenant_publish,archive,cookie=uc,csrf=us['csrf_token']),200,'tenant publishes own real website')[1]
        assert not tm['backup_available'] and web('/')==html
        tm=expect(call('GET',tenant_files,cookie=uc),200,'tenant lists own files')[1]
        assert not tm['backup_available']
        got=expect(call('POST',tenant_read,{'action':'read','path':'index.html','revision':tm['revision']},cookie=uc,csrf=us['csrf_token']),200,'tenant reads own file')[1]
        assert base64.b64decode(got['content'])==html and not got['backup_available']
        tm=expect(call('POST',tenant_edit,dict(action='create',path='.env',revision=tm['revision'],content='S0VZPWR1bW15'),cookie=uc,csrf=us['csrf_token']),200,'tenant creates private file in own site')[1]
        got=expect(call('POST',tenant_read,dict(action='read',path='.env',revision=tm['revision']),cookie=uc,csrf=us['csrf_token']),200,'tenant reads own private file')[1]
        assert base64.b64decode(got['content'])==b'KEY=dummy' and not got['backup_available']
        expect(call('POST','account/files/read?domain='+active[0]['domain'],dict(action='read',path='.env',revision=tm['revision']),cookie=uc,csrf=us['csrf_token']),403,'tenant cannot read peer private file')
        expect(call('POST',restore_path,b'',cookie=uc,csrf=us['csrf_token']),403,'tenant cannot restore administrator snapshot')
        # Race a bounded burst using one optimistic revision. Exactly one wins;
        # every other request must fail closed, never overwrite the winning edit.
        stress=os.environ.get('BLUECLOUDE_STRESS','0')=='1'
        rounds,workers=(6,16) if stress else (1,8)
        for round_id in range(rounds):
            prefix=f'assets/race-{round_id}-'
            def race(i):
                return call('POST',tenant_edit,{'action':'create','path':f'{prefix}{i}.txt','revision':tm['revision'],'content':'MQ=='},cookie=uc,csrf=us['csrf_token'])[0]
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                codes=list(pool.map(race,range(workers)))
            assert codes.count(200)==1 and all(c in (200,409,429) for c in codes), codes
            tm=expect(call('GET',tenant_files,cookie=uc),200,'tenant manifest after concurrent edits')[1]
            winners=[x['path'] for x in tm['files'] if x['path'].startswith(prefix)]
            assert len(winners)==1 and web('/'+winners[0])==b'1'
        print(f'PASS: {rounds*workers} concurrent edit attempts in {rounds} rounds, exactly one committed revision per round',flush=True)
        own=expect(call('GET','account/sites',cookie=uc),200,'read own assigned website')[1]
        assert [x['domain'] for x in own['sites']]==[assigned_domain]
        assert [x['domain'] for x in own['owners']]==[assigned_domain]
        assert len(own['accounts'])==1 and own['accounts'][0]['used_sites']==1 and own['accounts'][0]['max_sites']==1
        assert own['accounts'][0]['package_name']==package_name and own['packages']==[]
        stats=expect(call('GET','account/statistics',cookie=uc),200,'owned runtime statistics')[1]
        assert len(stats['sites'])==1 and stats['sites'][0]['domain']==qa_domain and stats['sites'][0]['user_id']==uid and stats['sites'][0]['state']=='active'
        m=stats['sites'][0]['metrics']; assert m['memory_bytes']>0 and m['memory_limit_bytes']==134217728 and m['cpu_limit_percent']==50 and m['task_limit']==8
        all_stats=expect(call('GET','admin/hosting/statistics',cookie=cookie),200,'administrator sees both runtimes')[1]
        assert sum(x['state']=='active' for x in all_stats['sites'])>=2 and any(x['domain']==qa_domain and x['user_id']==uid for x in all_stats['sites'])
        expect(call('POST','admin/hosting/account',{'login':fixture,'max_sites':0},cookie=cookie,csrf=csrf),409,'cannot remove account with assigned site')
        if len(qa_sites)>1:
            expect(call('POST','admin/hosting/assign',{'domain':qa_sites[1],'user_id':uid},cookie=cookie,csrf=csrf),409,'site quota enforced')
        expect(call('POST','admin/hosting/package',{'name':package_name,'max_sites':2},cookie=cookie,csrf=csrf),200,'update linked hosting package')
        own=expect(call('GET','account/sites',cookie=uc),200,'read propagated package quota')[1]
        assert own['accounts'][0]['max_sites']==2
        expect(call('POST','admin/hosting/assign',{'domain':assigned_domain,'user_id':0},cookie=uc,csrf=us['csrf_token']),403,'user cannot reassign website')
        expect(call('POST','admin/hosting/assign',{'domain':assigned_domain,'user_id':0},cookie=cookie,csrf=csrf),200,'return QA site to administrator pool')
        assigned_domain=None
        expect(call('GET',layout_query,cookie=cookie),404,'ownership change invalidates saved layout')
        expect(call('GET',tenant_files,cookie=uc),403,'former owner cannot list transferred website')
        expect(call('POST',tenant_read,{'action':'read','path':'index.html','revision':tm['revision']},cookie=uc,csrf=us['csrf_token']),403,'former owner cannot read transferred website')
        expect(call('POST',tenant_edit,{'action':'mkdir','path':'denied','revision':tm['revision']},cookie=uc,csrf=us['csrf_token']),403,'former owner cannot edit transferred website')
        assert expect(call('GET','account/statistics',cookie=uc),200,'transferred runtime no longer visible')[1]['sites']==[]
        own=expect(call('GET','account/sites',cookie=uc),200,'reassigned website no longer visible')[1]
        assert own['sites']==[] and own['owners']==[]
        expect(call('POST','admin/hosting/account',{'login':fixture,'max_sites':0},cookie=cookie,csrf=csrf),200,'remove unused hosting account')
        hosting_account=False
        expect(call('POST','admin/hosting/package/delete',{'name':package_name},cookie=cookie,csrf=csrf),200,'delete unused package')
        package_created=False
        new_password=secrets.token_urlsafe(32)
        expect(call('POST','account/password',{'current_password':fixture_password,'password':new_password},cookie=uc,csrf=us['csrf_token']),200,'change own password')
        expect(call('GET','auth/session',cookie=uc),401,'password change revoked old session')
        u=expect(call('POST','auth/login',{'login':fixture,'password':new_password}),200,'new password works')
        uc=u[2].split(';',1)[0]
        reset_password=secrets.token_urlsafe(32)
        expect(call('POST','admin/users/reset-password',{'id':uid,'password':reset_password},cookie=cookie,csrf=csrf),200,'administrator reset test-user password')
        expect(call('GET','auth/session',cookie=uc),401,'reset revoked test-user session')
        u=expect(call('POST','auth/login',{'login':fixture,'password':reset_password}),200,'reset password works')
        uc=u[2].split(';',1)[0]
        expect(call('POST','admin/users/revoke-sessions',{'id':uid},cookie=cookie,csrf=csrf),200,'administrator revokes test-user sessions')
        expect(call('GET','auth/session',cookie=uc),401,'revoked user session denied')
        u=expect(call('POST','auth/login',{'login':fixture,'password':reset_password}),200,'test user can sign in after revocation')
        uc=u[2].split(';',1)[0]
        expect(call('POST','admin/users/update',{'id':uid,'role':'user','enabled':False},cookie=cookie,csrf=csrf),200,'disable user')
        expect(call('GET','auth/session',cookie=uc),401,'disable revoked user session')
        expect(call('GET','admin/users',cookie=cookie),200,'list accounts')
        expect(call('GET','admin/audit',cookie=cookie),200,'read actual audit events')
    finally:
        try:
            if assigned_domain is not None:
                expect(call('POST','admin/hosting/assign',{'domain':assigned_domain,'user_id':0},cookie=cookie,csrf=csrf),200,'cleanup QA ownership')
            if hosting_account:
                expect(call('POST','admin/hosting/account',{'login':fixture,'max_sites':0},cookie=cookie,csrf=csrf),200,'cleanup QA hosting account')
            if package_created:
                expect(call('POST','admin/hosting/package/delete',{'name':package_name},cookie=cookie,csrf=csrf),200,'cleanup QA package')
            # Keep a disabled synthetic account as an auditable test record.
            expect(call('POST','admin/users/update',{'id':uid,'role':'user','enabled':False},cookie=cookie,csrf=csrf),200,'fixture cleanup (disabled)')
            print('Disabled synthetic account retained for audit:',fixture,flush=True)
        finally:
            if runtime_enabled:
                subprocess.run(['sudo','bash','installer/provision-php-preview.sh','disable',runtime_fixture],check=True)
                states=expect(call('GET','admin/hosting/statistics',cookie=cookie),200,'disabled runtime becomes static')[1]['sites']
                assert any(x['domain']==runtime_fixture and x['state']=='static' and 'metrics' not in x for x in states)
                print('Retained static QA fixture:',runtime_fixture,flush=True)
    # Custom roles use the same live auth/session flow; clean up by reassigning
    # and disabling the synthetic account before deleting its role.
    role_name='qa-role-'+secrets.token_hex(4)
    custom={'name':role_name,'metrics':True,'domains':True,'audit':False}
    expect(call('POST','admin/roles/create',custom,cookie=cookie),403,'role create requires CSRF')
    expect(call('POST','admin/roles/create',custom,cookie=cookie,csrf=csrf),200,'create custom role')
    custom_uid=None
    try:
        custom_login='qa-'+secrets.token_hex(6)
        custom_password=secrets.token_urlsafe(32)
        custom_uid=expect(call('POST','admin/users/create',{'login':custom_login,'password':custom_password,'role':'custom:'+role_name},cookie=cookie,csrf=csrf),201,'assign custom role')[1]['id']
        u=expect(call('POST','auth/login',{'login':custom_login,'password':custom_password}),200,'custom-role login')
        uc=u[2].split(';',1)[0]
        us=expect(call('GET','auth/session',cookie=uc),200,'custom-role session')[1]
        assert us['role']=='custom:'+role_name and us['permissions']=={'metrics':True,'domains':True,'audit':False}
        expect(call('GET','admin/metrics',cookie=uc),200,'custom role can read metrics')
        expect(call('GET','admin/preview-sites',cookie=uc),200,'custom role can read domains')
        for path in ('admin/users','admin/audit','admin/roles','agent/ping','admin/hosting/statistics'):
            expect(call('GET',path,cookie=uc),403,'custom role denied '+path)
        expect(call('POST','admin/preview-sites/create',{'domain':'denied.test'},cookie=uc,csrf=us['csrf_token']),403,'custom role denied site creation')
        expect(call('GET','admin/preview-sites/files?domain='+runtime_fixture,cookie=uc),403,'custom role denied static file management')
        expect(call('POST','admin/roles/delete',{'name':role_name},cookie=cookie,csrf=csrf),409,'assigned role cannot be deleted')
        custom.update(metrics=False,domains=False,audit=True)
        expect(call('POST','admin/roles/update',custom,cookie=cookie,csrf=csrf),200,'change permissions')
        expect(call('GET','auth/session',cookie=uc),401,'role change revoked existing session')
        u=expect(call('POST','auth/login',{'login':custom_login,'password':custom_password}),200,'custom user signs in again')
        uc=u[2].split(';',1)[0]
        expect(call('GET','admin/metrics',cookie=uc),403,'removed permission denied')
        expect(call('GET','admin/audit',cookie=uc),200,'new audit permission works')
    finally:
        if custom_uid is not None:
            expect(call('POST','admin/users/update',{'id':custom_uid,'role':'user','enabled':False},cookie=cookie,csrf=csrf),200,'custom fixture cleanup (disabled)')
        expect(call('POST','admin/roles/delete',{'name':role_name},cookie=cookie,csrf=csrf),200,'delete unassigned role')
    panel_domain=sites['panel_domain']
    assert panel_domain.endswith('.test') and panel_domain not in [site['domain'] for site in sites['sites']]
    for reserved in (panel_domain, 'child.'+panel_domain):
        expect(call('POST','admin/preview-sites/create',{'domain':reserved},cookie=cookie,csrf=csrf),409,'reject reserved panel namespace')
        expect(call('GET','admin/preview-sites/files?domain='+reserved,cookie=cookie),409,'reject management namespace for static files')
    expect(call('POST','admin/preview-sites/create',{'domain':'invalid.com'},cookie=cookie,csrf=csrf),400,'reject public domain')
    expect(call('POST','admin/preview-sites/create',{'domain':'denied.test'},cookie=cookie),403,'site create requires CSRF')
    expect(call('POST','auth/logout',{},cookie=cookie),403,'logout without CSRF denied')
    print('Restarting only panel API to test persisted session...',flush=True)
    subprocess.run(['sudo','systemctl','restart','hosting-panel-api.service'],check=True)
    for _ in range(20):
        try:
            if call('GET','health')[0]==200: break
        except (OSError,http.client.HTTPException): pass
        time.sleep(1)
    else: raise SystemExit('FAIL: API did not recover')
    r=expect(call('GET','auth/session',cookie=cookie),200,'session survives actual systemd restart')
    assert r[1]['csrf_token']==csrf
    expect(call('POST','auth/logout',{},cookie=cookie,csrf=csrf),200,'authenticated logout')
    expect(call('GET','auth/session',cookie=cookie),401,'revoked token denied')
finally:
    try:
        current=call('GET','auth/session',cookie=cookie)
        if current[0]==200: call('POST','auth/logout',{},cookie=cookie,csrf=current[1]['csrf_token'])
    except (OSError,http.client.HTTPException): pass
fd=os.open(credential_file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f: json.dump({'login':login,'password':password},f)
PY
cd panel-ui
printf '\n[live] Real Chromium login, dashboard, refresh, theme and logout\n'
env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy \
    PANEL_E2E_DOMAIN="$(cat /etc/hosting-panel/panel-domain)" PANEL_E2E_URL="https://$(cat /etc/hosting-panel/panel-domain):$port" PANEL_E2E_CERT="$cert" PANEL_E2E_CREDENTIAL_FILE="$credential_dir/credentials.json" npm run test:e2e
rm -f -- "$credential_dir/credentials.json"
cd ..
sudo bash tests/test-preview-live.sh
sudo bash tests/test-php-live.sh
echo 'Live authentication, custom roles, hosting ownership, site creation, static ZIP publication and rollback, file manager, tenant file access and concurrent edit protection, runtime statistics, multi-runtime isolation, PHP preview and Chromium checks passed.'
