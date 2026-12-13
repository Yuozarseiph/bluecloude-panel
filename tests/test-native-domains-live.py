#!/usr/bin/env python3
"""Explicit candidate VM acceptance. Creates disposable identities and domains.
No destructive cleanup of account files: route removal retains QA homes.
Run separately from build. No internet or WordPress downloads required.
"""
import argparse
import runpy
import http.client
import importlib.util
import os
import pathlib
import secrets
import ssl
import subprocess
import time

spec=importlib.util.spec_from_file_location('helpers',pathlib.Path(__file__).with_name('test-gate4-home-files-live.py'))
h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)


# Recovery polls every five seconds and briefly holds the site slot/shared
# hosting lock even when no work is found. Only these pre-operation busy
# responses are safe to replay. Never retry unknown outcomes or authorization
# failures, and never accept 429 in place of the expected security status.
def request_with_busy_retry(request, method, path, expected, *, attempts=61):
    busy = None
    if method == 'POST' and path in (
        '/account/domains', '/admin/hosting/domains',
        '/admin/hosting/lifecycle', '/admin/hosting/assign',
    ):
        busy = 'hosting_busy'
    elif method == 'POST' and path == '/account/home-files/op':
        busy = 'file_busy'
    deadline = time.monotonic() + 30
    for attempt in range(attempts):
        result = request()
        code, value, _ = result
        if (code == expected or code != 429 or busy is None
                or value != {'status': busy} or attempt + 1 == attempts):
            return result
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return result
        if attempt == 0:
            print(f'WAIT: {path} returned {busy}; retrying before assertion.', flush=True)
        time.sleep(min(.5, remaining))
        if time.monotonic() >= deadline:
            return result
    raise AssertionError('Invalid busy retry attempt limit')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test-recovery',action='store_true',help='On a disposable VM, stop the API and inject a lost completion for the newly created QA domain only.')
    parser.add_argument('--test-account-lifecycle',action='store_true',help='Suspend and restore the newly created native-only QA account.')
    parser.add_argument('--test-resource-readback',action='store_true',help='Verify two linked QA accounts, live kernel cap propagation and shared-runtime accounting.')
    args=parser.parse_args()
    if os.geteuid()!=0:raise SystemExit('Run on the disposable VM with sudo.')
    root=pathlib.Path(__file__).resolve().parents[1]
    commit=subprocess.check_output(['git','-c',f'safe.directory={root}','-C',str(root),'rev-parse','HEAD'],text=True).strip()
    deployed=pathlib.Path('/opt/hosting-panel/current/build-manifest/git-commit').read_text().strip()
    if commit!=deployed:raise SystemExit('Native lifecycle test requires the matching deployed source commit.')
    etc=pathlib.Path('/etc/hosting-panel')
    if (etc/'phase0-installed').read_text().strip() not in ('0.6.0','0.7.0'):raise SystemExit('Development candidate required.')
    port=int((etc/'port').read_text());ctx=ssl.create_default_context(cafile=str(etc/'tls/cert.pem'))
    admin=h.login(port,ctx,*runpy.run_path(str(pathlib.Path(__file__).with_name('qa_credentials.py')))['credentials']())
    tag=secrets.token_hex(4);names=[f'qa-native-a-{tag}',f'qa-native-b-{tag}'];users=[];ids=[];passwords=[]
    domain=f'qa-native-{tag}.test';sub=f'sub.{domain}';created=[]
    def call(method,path,actor=None,body=None,expect=200,csrf=True):
        cookie,token=actor or ('','')
        code,value,_=request_with_busy_retry(
            lambda: h.api_req(port,ctx,method,'/api/v1'+path,cookie,token if csrf else '',body),
            method,path,expect)
        assert code==expect,(method,path,code,expect,value)
        return value
    def list_domains(actor):return call('GET','/account/domains',actor)['domains']
    def row(actor,name):return next(v for v in list_domains(actor) if v['domain']==name)
    def mutation(actor,action,name,**kw):return call('POST','/account/domains',actor,dict(action=action,domain=name,**kw),expect=201 if action=='create' else 200)
    def web(name,path='/',expect=200,text=None):
        for secure in (False,True):
            n=8444 if secure else 8080;scheme='https' if secure else 'http'
            args=['curl','--noproxy','*','-sS','--max-time','5','--resolve',f'{name}:{n}:127.0.0.1','-w','\n%{http_code}']
            if secure:args+=['--cacert',str(etc/'preview-tls'/name/'cert.pem')]
            for _ in range(10):
                out=subprocess.run(args+[f'{scheme}://{name}:{n}{path}'],capture_output=True,text=True,check=True).stdout
                body,code=out.rsplit('\n',1)
                if int(code)==expect and (text is None or text in body):break
                time.sleep(.25)
            else:raise AssertionError((name,path,code,expect,body[:100]))
    package=f'qa-res-{tag}'
    try:
        if args.test_resource_readback:
            call('POST','/admin/hosting/package',admin,{'name':package,'max_sites':2})
        for name in names:
            password=secrets.token_hex(16);passwords.append(password)
            u=call('POST','/admin/users/create',admin,{'login':name,'password':password,'role':'user'},201);ids.append(u['id'])
            quota={'package_name':package} if args.test_resource_readback else {'max_sites':2}
            call('POST','/admin/hosting/account',admin,dict(login=name,**quota))
            users.append(h.login(port,ctx,name,password))
        a,b=users
        call('GET','/account/domains',None,expect=401)
        call('GET','/admin/hosting/domains',a,expect=403)
        call('POST','/account/domains',a,{'action':'create','domain':domain,'mode':'static'},403,csrf=False)
        mutation(a,'create',domain,primary=True,mode='static');created.append(domain)
        first=row(a,domain);assert first['relative_root']=='public_html' and first['state']=='active'
        call('POST','/account/domains',b,{'action':'delete','domain':domain,'generation':first['generation']},403)
        assert not list_domains(b)
        call('POST','/account/domains',a,{'action':'create','domain':sub,'relative_root':'../outside','mode':'static'},400)
        call('POST','/account/domains',a,{'action':'create','domain':sub,'relative_root':'public_html/sub','mode':'static'},409)
        mutation(a,'create',sub,mode='static');created.append(sub);assert row(a,sub)['relative_root']==sub
        call('POST','/account/domains',a,{'action':'create','domain':f'extra-{tag}.test','mode':'static'},409)
        call('POST','/account/home-files/op',a,{'action':'create','path':'public_html/index.html','content':'NATIVE_ACCOUNT_OK'})
        web(domain,text='NATIVE_ACCOUNT_OK')
        if args.test_recovery:
            # Simulate API death after the worker completed, but before SQLite
            # recorded success. The only modified row is this new QA domain.
            subprocess.run(['systemctl','stop','hosting-panel-api.service'],check=True)
            try:
                code="""import sqlite3,sys,time
with sqlite3.connect('file:/var/lib/hosting-panel/panel.sqlite3?mode=rw',uri=True) as db:
    c=db.execute('UPDATE hosting_managed_domains SET state=?,updated_at=? WHERE domain=? AND user_id=? AND generation=? AND state=? AND operation=?',('pending',int(time.time())-121,sys.argv[1],int(sys.argv[2]),int(sys.argv[3]),'active','apply'))
    assert c.rowcount==1,'Unexpected QA route state'
"""
                subprocess.run(['runuser','-u','hosting-panel-api','--','python3','-I','-c',code,domain,str(ids[0]),str(first['generation'])],check=True)
            finally:
                subprocess.run(['systemctl','start','hosting-panel-api.service'],check=True)
            deadline=time.monotonic()+180
            while time.monotonic()<deadline:
                try: current=row(a,domain)
                except (OSError,http.client.HTTPException):time.sleep(2);continue
                if current['state']=='active':
                    assert current==first,('Recovered intent changed',current,first)
                    break
                assert current['state']=='pending',('Automatic recovery failed',current)
                time.sleep(2)
            else:raise AssertionError('Automatic recovery did not converge')
            web(domain,text='NATIVE_ACCOUNT_OK')
            print('PASS: recovered lost SQLite completion after API restart without changing route generation or content.')
        # Primary is metadata only: roots, generation, HTTP/TLS and files remain intact.
        second=row(a,sub)
        call('POST','/account/home-files/op',a,{'action':'create','path':sub+'/index.html','content':'NATIVE_SECONDARY_OK'})
        promote=dict(action='promote_primary',domain=sub,generation=second['generation'],previous_primary=domain,previous_generation=first['generation'])
        call('POST','/account/domains',b,promote,403)
        call('POST','/account/domains',a,promote,403,csrf=False)
        call('POST','/account/domains',a,dict(promote,previous_generation=first['generation']+1),409)
        call('POST','/account/domains',a,promote)
        assert row(a,domain)==dict(first,primary=False)
        assert row(a,sub)==dict(second,primary=True)
        call('POST','/account/domains',a,promote,409)
        web(domain,text='NATIVE_ACCOUNT_OK');web(sub,text='NATIVE_SECONDARY_OK')
        call('POST','/admin/hosting/domains',admin,dict(action='promote_primary',domain=domain,user_id=ids[0],generation=first['generation'],previous_primary=sub,previous_generation=second['generation']))
        assert row(a,domain)==first and row(a,sub)==second
        subprocess.run(['python3','-I',str(root/'installer/managed-domain-request.py'),'--verify-all'],check=True)
        print('PASS: atomic primary designation, stale/peer/CSRF denial and intact route journals, HTTP/TLS and content.')
        mutation(a,'suspend',domain,generation=first['generation']);web(domain,expect=503)
        generation=row(a,domain)['generation'];mutation(a,'resume',domain,generation=generation);web(domain,text='NATIVE_ACCOUNT_OK')
        generation=row(a,domain)['generation'];mutation(a,'configure',domain,generation=generation,relative_root='public_html',primary=True,mode='php')
        call('POST','/account/home-files/op',a,{'action':'create','path':'public_html/live.php','content':'<?php echo "NATIVE_PHP_OK"; ?>'})
        web(domain,'/live.php',text='NATIVE_PHP_OK')
        service=f'bluecloude-php-account@bcacct-{ids[0]}.service'
        def runtime(active):
            for prop,expected in (('ActiveState','active' if active else 'inactive'),('UnitFileState','enabled' if active else 'disabled')):
                actual=subprocess.check_output(['systemctl','show','--property='+prop,'--value',service],text=True).strip()
                assert actual==expected,(service,prop,actual,expected)
        def change(action,name,**kw):
            mutation(a,action,name,generation=row(a,name)['generation'],**kw)
        runtime(True)
        change('configure',sub,relative_root=sub,primary=False,mode='php')
        call('POST','/account/home-files/op',a,{'action':'create','path':sub+'/live.php','content':'<?php echo "SIBLING_PHP_OK"; ?>'})
        web(sub,'/live.php',text='SIBLING_PHP_OK')
        if args.test_resource_readback:
            def verify_limits(actor, uid, expected, state, shared_domains):
                snapshot=call('GET','/account/statistics',actor)
                assert len(snapshot.get('accounts',[]))==1,snapshot
                sample=snapshot['accounts'][0]
                assert sample['user_id']==uid,sample
                assert sample['limits']==dict(state=state,desired=expected,kernel=expected),sample
                assert {r['domain'] for r in snapshot['sites']}==set(shared_domains),snapshot
                for r in snapshot['sites']:
                    assert r['state']=='shared' and 'metrics' not in r,r
                if shared_domains:
                    assert sample['state']=='active' and sample['metrics']['memory_bytes']>0,sample
                    assert sample['metrics']['cpu_limit_percent']==expected['cpu_percent'],sample
                    assert sample['metrics']['memory_limit_bytes']==expected['memory_bytes'],sample
                    assert sample['metrics']['task_limit']==expected['tasks'],sample
                else:
                    assert sample['state']=='inactive' and 'metrics' not in sample,sample
            initial=dict(cpu_percent=50,memory_bytes=128*1048576,tasks=32,io_bandwidth_bytes=None,io_iops_max=None)
            verify_limits(a,ids[0],initial,'matched',[domain,sub])
            verify_limits(b,ids[1],initial,'idle',[])
            call('GET','/admin/hosting/statistics',b,expect=403)
            call('POST','/admin/hosting/package',admin,dict(name=package,max_sites=2,cpu_quota_percent=75,memory_max_mb=192,tasks_max=48))
            changed=dict(cpu_percent=75,memory_bytes=192*1048576,tasks=48,io_bandwidth_bytes=None,io_iops_max=None)
            verify_limits(a,ids[0],changed,'matched',[domain,sub])
            verify_limits(b,ids[1],changed,'idle',[])
            all_stats=call('GET','/admin/hosting/statistics',admin)
            for uid in ids:
                sample=next(r for r in all_stats['accounts'] if r['user_id']==uid)
                assert sample['limits']['kernel']==changed,sample
            web(domain,'/live.php',text='NATIVE_PHP_OK');web(sub,'/live.php',text='SIBLING_PHP_OK')
            runtime(True)
            print('PASS: linked package propagation to live and idle kernel slices, shared-runtime accounting and peer isolation.')
        change('suspend',domain);web(domain,'/live.php',expect=503);runtime(True)
        web(sub,'/live.php',text='SIBLING_PHP_OK')
        change('suspend',sub);web(sub,'/live.php',expect=503);runtime(False)
        change('resume',domain);runtime(True);web(domain,'/live.php',text='NATIVE_PHP_OK')
        web(sub,'/live.php',expect=503)
        change('configure',domain,relative_root='public_html',primary=True,mode='static');runtime(False)
        web(domain,text='NATIVE_ACCOUNT_OK');web(domain,'/live.php',expect=404)
        change('resume',sub);runtime(True);web(sub,'/live.php',text='SIBLING_PHP_OK')
        print('PASS: shared PHP remains active for a sibling, stops and disables on last suspend/static switch, resumes without data loss.')
        if args.test_account_lifecycle:
            # Keep one domain independently suspended across the account cycle.
            change('suspend',domain)
            def account():
                return next(v for v in call('GET','/admin/hosting',admin)['accounts'] if v['user_id']==ids[0])
            def transition(action,revision):
                return dict(user_id=ids[0],revision=revision,action=action)
            def await_phase(expected):
                deadline=time.monotonic()+240
                while time.monotonic()<deadline:
                    current=account()
                    assert not current['lifecycle_failed'],current
                    if current['lifecycle_state']==expected:return current
                    time.sleep(2)
                raise AssertionError(('account lifecycle timeout',expected,current))
            initial=account();assert initial['lifecycle_eligible'] and initial['lifecycle_state']=='active'
            request=transition('suspend',initial['lifecycle_revision'])
            call('POST','/admin/hosting/lifecycle',b,request,403)
            call('POST','/admin/hosting/lifecycle',admin,request,403,csrf=False)
            call('POST','/admin/hosting/lifecycle',admin,transition('suspend',initial['lifecycle_revision']+1),409)
            call('POST','/admin/hosting/lifecycle',admin,request,202)
            suspended=await_phase('suspended');assert not suspended['enabled']
            web(domain,expect=503);web(sub,'/live.php',expect=503);runtime(False)
            call('GET','/auth/session',a,expect=401)
            call('GET','/account/home-files/list?path=',a,expect=401)
            call('GET',f'/admin/hosting/home-files/list?account_id={ids[0]}',admin,expect=409)
            call('POST','/auth/login',None,dict(login=names[0],password=passwords[0]),401)
            call('POST','/admin/users/update',admin,dict(id=ids[0],role='user',enabled=True),409)
            call('POST','/admin/hosting/lifecycle',admin,transition('resume',suspended['lifecycle_revision']),202)
            restored=await_phase('active');assert restored['enabled']
            call('GET','/auth/session',a,expect=401)
            a=h.login(port,ctx,names[0],passwords[0])
            assert row(a,domain)['suspended'] and not row(a,sub)['suspended']
            web(domain,expect=503);web(sub,'/live.php',text='SIBLING_PHP_OK');runtime(True)
            change('resume',domain);web(domain,text='NATIVE_ACCOUNT_OK')
            print('PASS: account lifecycle blocks login and home files, stops PHP, and restores only previously active domains.')
        call('POST','/admin/hosting/assign',admin,{'domain':domain,'user_id':ids[1]},409)
        call('POST','/account/domains',a,{'action':'delete','domain':domain,'generation':1},409)
        subprocess.run(['python3','-I',str(pathlib.Path(__file__).resolve().parents[1]/'installer/managed-domain-request.py'),'--verify-all'],check=True)
        for name in reversed(created.copy()):
            mutation(a,'delete',name,generation=row(a,name)['generation']);created.remove(name)
        assert not list_domains(a)
        runtime(False)
        assert (pathlib.Path('/home')/f'bcacct-{ids[0]}'/sub/'live.php').read_text()=='<?php echo "SIBLING_PHP_OK"; ?>'
        assert (pathlib.Path('/home')/f'bcacct-{ids[0]}'/'public_html/index.html').read_text()=='NATIVE_ACCOUNT_OK'
        print('PASS: native domains, quota, ownership, CSRF, roots, HTTP/TLS, suspend/resume, PHP switch, deletion with retained files.')
    finally:
        # Never destroy tenant files or hide test failures. Incomplete routes
        # are retained explicitly for journal investigation/retry.
        if created:print('Retained QA routes for inspection:',', '.join(created))
        print('QA accounts retained:',', '.join(names))
        if args.test_resource_readback:print('QA package retained:',package)

if __name__=='__main__':main()
