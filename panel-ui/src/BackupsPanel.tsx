import {useEffect,useState} from 'react';
import {ConfirmDialog,Feedback,RolePicker,primaryClass,secondaryClass} from './Controls';
import type {Identity} from './identity';
import t from './locales/en.json';

type Account={user_id:number;login:string;enabled:boolean};
type BackupItem={backup_id:string;account_id:number;created_at:number;size_bytes:number;files_count:number;databases:string[];restore_eligible?:boolean};

function formatBytes(b:number):string{
 if(b<1024)return `${b} B`;
 if(b<1024*1024)return `${(b/1024).toFixed(1)} KiB`;
 return `${(b/(1024*1024)).toFixed(1)} MiB`;
}

export function BackupsPanel({session,admin,accounts,revision,standalone=false}:{session:Identity;admin:boolean;accounts:Account[];revision:number;standalone?:boolean}){
 const [accountId,setAccountId]=useState<string>(()=>accounts[0]?String(accounts[0].user_id):'');
 const [items,setItems]=useState<BackupItem[]>([]);
 const [busy,setBusy]=useState(false),[fb,setFb]=useState({error:'',notice:''});
 const [restoreTarget,setRestoreTarget]=useState(''),[deleteTarget,setDeleteTarget]=useState('');
 const [localRev,setLocalRev]=useState(0);

 useEffect(()=>{
  if(admin&&accounts[0]&&!accounts.some(a=>String(a.user_id)===accountId))setAccountId(String(accounts[0].user_id));
 },[admin,accountId,accounts]);

 useEffect(()=>{
  if(accounts.length===0||(admin&&!accountId))return;
  let cancelled=false;
  const url=admin?`/api/v1/admin/hosting/backups?account_id=${encodeURIComponent(accountId)}`:'/api/v1/account/backups';
  fetch(url,{credentials:'same-origin',cache:'no-store'}).then(async r=>{
   if(!r.ok)throw new Error('load');
   return await r.json() as {backups?:BackupItem[]};
  }).then(d=>{
   if(!cancelled)setItems(Array.isArray(d.backups)?d.backups:[]);
  }).catch(()=>{if(!cancelled)setFb({error:t.backup_error,notice:''});});
  return ()=>{cancelled=true;};
 },[admin,accountId,accounts.length,revision,localRev]);

 async function createBackup(){
  if(busy)return;
  setBusy(true);setFb({error:'',notice:''});
  const url=admin?'/api/v1/admin/hosting/backups/create':'/api/v1/account/backups/create';
  try{
   const r=await fetch(url,{method:'POST',credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(100000),headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token},body:JSON.stringify(admin?{account_id:Number(accountId)}:{})});
   if(!r.ok){setFb({error:t.backup_error,notice:''});return;}
   setLocalRev(n=>n+1);setFb({error:'',notice:t.backup_created});
  }catch{setFb({error:t.backup_error,notice:''});}finally{setBusy(false);}
 }

 async function downloadBackup(id:string){
  if(busy)return;
  setBusy(true);setFb({error:'',notice:''});
  const url=admin?'/api/v1/admin/hosting/backups/download':'/api/v1/account/backups/download';
  try{
   const r=await fetch(url,{method:'POST',credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(120000),headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token},body:JSON.stringify(admin?{account_id:Number(accountId),backup_id:id}:{backup_id:id})});
   if(!r.ok){setFb({error:t.backup_download_error,notice:''});return;}
   const blob=await r.blob();
   const href=URL.createObjectURL(blob);
   const a=document.createElement('a');
   a.href=href;
   a.download=`bcacct-${admin?accountId:session.user_id}-${id}.tar.gz`;
   a.click();
   URL.revokeObjectURL(href);
  }catch{setFb({error:t.backup_download_error,notice:''});}finally{setBusy(false);}
 }

 async function confirmRestore(){
  const id=restoreTarget;setRestoreTarget('');
  if(!id||busy||!items.some(b=>b.backup_id===id&&b.restore_eligible===true))return;
  setBusy(true);setFb({error:'',notice:''});
  const url=admin?'/api/v1/admin/hosting/backups/restore':'/api/v1/account/backups/restore';
  try{
   const r=await fetch(url,{method:'POST',credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(100000),headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token},body:JSON.stringify(admin?{account_id:Number(accountId),backup_id:id}:{backup_id:id})});
   if(!r.ok){setFb({error:t.backup_error,notice:''});return;}
   setLocalRev(n=>n+1);setFb({error:'',notice:t.backup_restored});
  }catch{setFb({error:t.backup_error,notice:''});}finally{setBusy(false);}
 }

 async function confirmDelete(){
  const id=deleteTarget;setDeleteTarget('');
  if(!id||busy)return;
  setBusy(true);setFb({error:'',notice:''});
  const url=admin?'/api/v1/admin/hosting/backups/delete':'/api/v1/account/backups/delete';
  try{
   const r=await fetch(url,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token},body:JSON.stringify(admin?{account_id:Number(accountId),backup_id:id}:{backup_id:id})});
   if(!r.ok){setFb({error:t.backup_error,notice:''});return;}
   setLocalRev(n=>n+1);setFb({error:'',notice:t.backup_deleted});
  }catch{setFb({error:t.backup_error,notice:''});}finally{setBusy(false);}
 }

 if(!standalone&&admin&&accounts.length===0)return null;
 return <section className="mt-6 rounded-xl border border-border bg-surface p-5">
  <div className="flex flex-wrap items-center justify-between gap-3">
   <div><h2 className="font-semibold">{t.backup_title}</h2><p className="mt-1 text-sm text-muted">{t.backup_scope}</p></div>
   {accounts.length>0&&<button type="button" className={primaryClass} disabled={busy||(admin&&!accountId)} onClick={()=>void createBackup()}>{busy?t.backup_creating:t.backup_create}</button>}
  </div>
  {accounts.length===0?<p className="mt-4 text-sm text-muted">{t.hosting_no_account}</p>:<>
   {admin&&<div className="mt-4 max-w-xs"><RolePicker label={t.php_settings_account} value={accountId} onChange={setAccountId} options={accounts.map(a=>({value:String(a.user_id),label:a.login}))} disabled={busy}/></div>}
   <div className="mt-4"><Feedback {...fb}/></div>
   {items.length===0?<p className="mt-3 text-sm text-muted">{t.backup_empty}</p>:<div className="mt-3 overflow-x-auto"><table className="w-full text-sm"><thead className="text-muted"><tr>{[t.backup_id,t.backup_created_at,t.backup_size,t.backup_databases,t.hosting_actions].map(h=><th key={h} scope="col" className="p-3 text-start">{h}</th>)}</tr></thead><tbody>{items.map(b=><tr key={b.backup_id} className="border-t border-border"><td className="p-3 font-mono text-xs">{b.backup_id}</td><td className="p-3 text-muted">{new Date(b.created_at*1000).toLocaleString()}</td><td className="p-3 text-muted">{formatBytes(b.size_bytes)}</td><td className="p-3 text-muted">{b.databases.length}</td><td className="p-3"><div className="flex flex-wrap gap-2"><button type="button" className={secondaryClass} disabled={busy} onClick={()=>void downloadBackup(b.backup_id)}>{t.backup_download}</button><button type="button" className={secondaryClass} disabled={busy||b.restore_eligible!==true} onClick={()=>setRestoreTarget(b.backup_id)}>{t.backup_restore}</button>{b.restore_eligible!==true&&<span className="self-center text-xs text-muted">{t.backup_legacy_review}</span>}<button type="button" className={secondaryClass} disabled={busy} onClick={()=>setDeleteTarget(b.backup_id)}>{t.backup_delete}</button></div></td></tr>)}</tbody></table></div>}
  </>}
  {restoreTarget&&<ConfirmDialog title={t.backup_restore} onConfirm={()=>void confirmRestore()} onCancel={()=>setRestoreTarget('')}>{t.backup_restore_confirm} {restoreTarget}?</ConfirmDialog>}
  {deleteTarget&&<ConfirmDialog title={t.backup_delete} onConfirm={()=>void confirmDelete()} onCancel={()=>setDeleteTarget('')}>{t.backup_delete_confirm} {deleteTarget}?</ConfirmDialog>}
 </section>;
}

export function BackupsPage({session}:{session:Identity}){
 const admin=session.role==='admin';
 const [accounts,setAccounts]=useState<Account[]>([]),[revision,setRevision]=useState(0),[loading,setLoading]=useState(true),[loadError,setLoadError]=useState('');
 useEffect(()=>{
  const c=new AbortController();setLoading(true);setLoadError('');
  fetch(admin?'/api/v1/admin/hosting':'/api/v1/account/sites',{credentials:'same-origin',cache:'no-store',signal:c.signal})
   .then(r=>{if(!r.ok)throw Error();return r.json() as Promise<{accounts?:Account[]}>;})
   .then(v=>{if(!c.signal.aborted)setAccounts(Array.isArray(v.accounts)?v.accounts:[]);})
   .catch(()=>{if(!c.signal.aborted)setLoadError(t.hosting_load_error);})
   .finally(()=>{if(!c.signal.aborted)setLoading(false);});
  return ()=>c.abort();
 },[admin,revision,session.user_id]);
 return <>
  <div className="flex flex-wrap items-center justify-between gap-3">
   <div><h1 className="text-3xl font-semibold tracking-tight">{t.backups}</h1><p className="mt-2 text-sm text-muted">{t.backups_page_scope}</p></div>
   <button type="button" className={secondaryClass} disabled={loading} onClick={()=>setRevision(n=>n+1)}>{t.sites_refresh}</button>
  </div>
  <div className="mt-4"><Feedback error={loadError}/>{loading&&<p role="status" className="text-sm text-muted">{t.sites_loading}</p>}</div>
  {!loading&&!loadError&&<BackupsPanel session={session} admin={admin} accounts={accounts} revision={revision} standalone/>}
 </>;
}
