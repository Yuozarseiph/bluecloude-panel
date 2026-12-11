import {useState,type FormEvent} from 'react';
import {Field,Feedback,primaryClass,secondaryClass} from './Controls';
import type {Identity} from './identity';
import t from './locales/en.json';

type Site={domain:string;document_root:string;php_preview:boolean;php_dynamic?:boolean;managed?:boolean};
type Account={user_id:number;enabled:boolean};

export function PHPHostingAction({session,site,account,onEnabled,disabled=false}:{session:Identity;site:Site;account?:Account;onEnabled:()=>void;disabled?:boolean}){
 const [open,setOpen]=useState(false),[root,setRoot]=useState(site.domain),[issue,setIssue]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const admin=session.role==='admin';
 if(!account?.enabled||(!admin&&account.user_id!==session.user_id))return null;
 if(site.managed)return <span className="text-xs text-muted">{t.native_domains_managed}</span>;
 if(site.php_dynamic)return <span className="text-sm font-medium text-ink">{t.sites_dynamic_type}</span>;
 if(site.php_preview||site.document_root.startsWith('/home/'))return <span className="text-xs text-muted">{t.php_activation_migration_required}</span>;
 async function enable(e:FormEvent){
  e.preventDefault();if(busy||disabled)return;setIssue('');setError('');
  const relative=root.trim(),parts=relative.split('/');
  if(relative.length>240||parts.length>8||!parts.every(p=>/^(?:[a-z0-9][a-z0-9._-]{0,62}[a-z0-9]|[a-z0-9])$/.test(p))){setIssue(t.php_activation_invalid_root);return;}
  setBusy(true);
  try{
   const response=await fetch(admin?'/api/v1/admin/hosting/php/enable':'/api/v1/account/php/enable',{method:'POST',credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(60000),headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token},body:JSON.stringify({domain:site.domain,relative_root:relative})});
   if(!response.ok){setError(response.status===401||response.status===403?t.management_access_denied:t.php_activation_failed);return;}
   setOpen(false);onEnabled();
  }catch{setError(t.php_activation_failed);}finally{setBusy(false);}
 }
 return open?<form noValidate onSubmit={enable} className="min-w-[220px] max-w-sm space-y-3 rounded-lg border border-border p-3">
  <Field label={t.php_activation_root} value={root} onChange={v=>{setRoot(v);setIssue('');setError('');}} error={issue} help={t.php_activation_root_help} disabled={busy||disabled}/>
  <p className="text-xs text-muted">{t.php_activation_warning}</p>
  <Feedback error={error}/>
  <div className="flex flex-wrap gap-2"><button type="submit" className={primaryClass} disabled={busy||disabled}>{busy?t.php_activation_enabling:t.php_activation_confirm}</button><button type="button" className={secondaryClass} disabled={busy} onClick={()=>{setOpen(false);setError('');setIssue('');}}>{t.ui_cancel}</button></div>
 </form>:<button type="button" className={secondaryClass} disabled={disabled} onClick={()=>setOpen(true)}>{t.php_activation_enable}</button>;
}
