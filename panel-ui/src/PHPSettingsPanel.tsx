import {useEffect,useState,type FormEvent} from 'react';
import {Field,Feedback,RolePicker,primaryClass,secondaryClass} from './Controls';
import type {Identity} from './identity';
import t from './locales/en.json';

type Account={user_id:number;login:string;enabled:boolean};
type PHPSettings={account_id:number;memory_limit_mb:number;upload_max_filesize_mb:number;post_max_size_mb:number;max_execution_time:number;pm_max_children:number;display_errors:boolean;cap_memory_limit_mb:number;cap_pm_max_children:number};
type PHPRuntime={version:string;extensions:string[];fpm_status:string};

export function PHPSettingsPanel({session,admin,accounts,revision}:{session:Identity;admin:boolean;accounts:Account[];revision:number}){
 const [accountId,setAccountId]=useState<string>(()=>accounts[0]?String(accounts[0].user_id):'');
 const [settings,setSettings]=useState<PHPSettings|null>(null);
 const [runtime,setRuntime]=useState<PHPRuntime|null>(null);
 const [mem,setMem]=useState('128'),[upload,setUpload]=useState('32'),[post,setPost]=useState('32'),[execTime,setExecTime]=useState('30'),[children,setChildren]=useState('4'),[dispErr,setDispErr]=useState(false);
 const [showExt,setShowExt]=useState(false);
 const [busy,setBusy]=useState(false),[fb,setFb]=useState({error:'',notice:''});

 useEffect(()=>{
  if(admin&&!accountId&&accounts[0])setAccountId(String(accounts[0].user_id));
 },[admin,accountId,accounts]);

 useEffect(()=>{
  if(admin&&!accountId)return;
  let cancelled=false;
  setFb({error:'',notice:''});
  const url=admin?`/api/v1/admin/hosting/php/settings?account_id=${encodeURIComponent(accountId)}`:'/api/v1/account/php/settings';
  fetch(url,{credentials:'same-origin',cache:'no-store'}).then(async r=>{
   if(!r.ok)throw new Error('load');
   return await r.json() as {settings:PHPSettings;runtime:PHPRuntime};
  }).then(d=>{
   if(cancelled)return;
   setSettings(d.settings);setRuntime(d.runtime);
   setMem(String(d.settings.memory_limit_mb));setUpload(String(d.settings.upload_max_filesize_mb));
   setPost(String(d.settings.post_max_size_mb));setExecTime(String(d.settings.max_execution_time));
   setChildren(String(d.settings.pm_max_children));setDispErr(d.settings.display_errors);
  }).catch(()=>{if(!cancelled)setFb({error:t.php_settings_load_error,notice:''});});
  return ()=>{cancelled=true;};
 },[admin,accountId,revision]);

 async function save(e:FormEvent){
  e.preventDefault();if(busy)return;
  setBusy(true);setFb({error:'',notice:''});
  const url=admin?'/api/v1/admin/hosting/php/settings':'/api/v1/account/php/settings';
  const payload:Record<string,unknown>={
   memory_limit_mb:Number(mem),upload_max_filesize_mb:Number(upload),post_max_size_mb:Number(post),
   max_execution_time:Number(execTime),pm_max_children:Number(children),display_errors:dispErr
  };
  if(admin)payload.account_id=Number(accountId);
  try{
   const r=await fetch(url,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token},body:JSON.stringify(payload)});
   if(!r.ok){setFb({error:t.php_settings_save_error,notice:''});return;}
   const d=await r.json() as {settings:PHPSettings;runtime:PHPRuntime};
   setSettings(d.settings);setRuntime(d.runtime);
   setFb({error:'',notice:t.php_settings_saved});
  }catch{setFb({error:t.php_settings_save_error,notice:''});}finally{setBusy(false);}
 }

 async function reloadFpm(){
  if(busy)return;
  setBusy(true);setFb({error:'',notice:''});
  const url=admin?'/api/v1/admin/hosting/php/reload':'/api/v1/account/php/reload';
  try{
   const r=await fetch(url,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token},body:JSON.stringify(admin?{account_id:Number(accountId)}:{})});
   if(!r.ok){setFb({error:t.php_settings_reload_error,notice:''});return;}
   const d=await r.json() as {fpm_status?:string};
   if(runtime&&d.fpm_status)setRuntime({...runtime,fpm_status:d.fpm_status});
   setFb({error:'',notice:t.php_settings_reloaded});
  }catch{setFb({error:t.php_settings_reload_error,notice:''});}finally{setBusy(false);}
 }

 if(admin&&accounts.length===0)return null;
 return <section className="mt-6 rounded-xl border border-border bg-surface p-5">
  <div className="flex flex-wrap items-center justify-between gap-3">
   <div><h2 className="font-semibold">{t.php_settings_title}</h2><p className="mt-1 text-sm text-muted">{t.php_settings_scope}</p></div>
   {runtime&&<div className="flex flex-wrap items-center gap-3 text-xs text-muted">
    <span>{t.php_settings_version}: <strong className="text-ink">{runtime.version}</strong></span>
    <span>{t.php_settings_fpm}: <strong className="text-ink">{runtime.fpm_status}</strong></span>
    <button type="button" className={secondaryClass} onClick={()=>setShowExt(v=>!v)}>{showExt?t.php_settings_hide_ext:t.php_settings_show_ext} ({runtime.extensions.length})</button>
   </div>}
  </div>
  {showExt&&runtime&&<p className="mt-3 rounded-lg border border-border p-3 text-xs text-muted break-words">{runtime.extensions.join(', ')}</p>}
  <form noValidate onSubmit={save} className="mt-4 space-y-4">
   {admin&&<RolePicker label={t.php_settings_account} value={accountId} onChange={setAccountId} options={accounts.map(a=>({value:String(a.user_id),label:a.login}))} disabled={busy}/>}
   {settings&&<div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
    <Field label={t.php_settings_memory} value={mem} onChange={setMem} help={t.php_settings_memory_help.replace('{cap}',String(settings.cap_memory_limit_mb))} disabled={busy}/>
    <Field label={t.php_settings_upload} value={upload} onChange={setUpload} disabled={busy}/>
    <Field label={t.php_settings_post} value={post} onChange={setPost} disabled={busy}/>
    <Field label={t.php_settings_exec} value={execTime} onChange={setExecTime} disabled={busy}/>
    <Field label={t.php_settings_children} value={children} onChange={setChildren} help={t.php_settings_children_help.replace('{cap}',String(settings.cap_pm_max_children))} disabled={busy}/>
   </div>}
   <div><button type="button" role="switch" aria-checked={dispErr} className={secondaryClass} disabled={busy} onClick={()=>setDispErr(v=>!v)}>{t.php_settings_display_errors}: {dispErr?'On':'Off'}</button></div>
   <div className="flex flex-wrap gap-2">
    <button type="submit" className={primaryClass} disabled={busy||!settings}>{t.php_settings_save}</button>
    <button type="button" className={secondaryClass} disabled={busy||!settings} onClick={()=>void reloadFpm()}>{t.php_settings_reload}</button>
   </div>
   <Feedback {...fb}/>
  </form>
 </section>;
}
