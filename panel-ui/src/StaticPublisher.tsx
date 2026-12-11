import {useEffect,useRef,useState} from 'react';
import {FolderOpen,Upload,Undo2} from 'lucide-react';
import t from './locales/en.json';
import {RolePicker,Feedback,ConfirmDialog,primaryClass,secondaryClass} from './Controls';
import type {Identity} from './identity';

import {StaticFileManager,sizeText,type StaticManifest as Manifest,type FileCommand} from './StaticFileManager';
export function StaticPublisher({session,domains}:{session:Identity;domains:string[]}){
 const [domain,setDomain]=useState(''),[file,setFile]=useState<File|null>(null),[manifest,setManifest]=useState<Manifest|null>(null),[busy,setBusy]=useState(false),[loading,setLoading]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[confirm,setConfirm]=useState<'publish'|'restore'|null>(null),[revision,setRevision]=useState(0);
 const picker=useRef<HTMLInputElement>(null);
 const selected=domains.includes(domain)?domain:'';
 const admin=session.role==='admin';
 const prefix=admin?'/api/v1/admin/preview-sites':'/api/v1/account/files';
 const endpoint=(op:string)=>`${prefix}${!admin&&op==='files'?'':'/'+op}?domain=${encodeURIComponent(selected)}`;
 useEffect(()=>{setManifest(null);if(!selected){setLoading(false);return;}const c=new AbortController();setLoading(true);fetch(endpoint('files'),{cache:'no-store',credentials:'same-origin',signal:c.signal}).then(async r=>{if(!r.ok)throw Error();return await r.json() as Manifest;}).then(v=>{if(!c.signal.aborted)setManifest(v);}).catch(()=>{if(!c.signal.aborted)setError(t.static_list_error);}).finally(()=>{if(!c.signal.aborted)setLoading(false);});return()=>c.abort();},[selected,revision,prefix]);
 async function execute(op:'publish'|'restore'){
  if(busy||!selected||(op==='publish'&&!file)||(op==='restore'&&!admin))return;
  setConfirm(null);setBusy(true);setError('');setNotice('');
  try{const headers:Record<string,string>={'X-CSRF-Token':session.csrf_token};if(op==='publish')headers['Content-Type']='application/zip';const r=await fetch(endpoint(op),{method:'POST',credentials:'same-origin',cache:'no-store',headers,body:op==='publish'?file:undefined,signal:AbortSignal.timeout(70000)});
  if(r.ok){setManifest(await r.json() as Manifest);setNotice(op==='publish'?t.static_published:t.static_restored);setFile(null);if(picker.current)picker.current.value='';}
  else if(r.status===400||r.status===413||r.status===415)setError(t.static_invalid);
  else if(r.status===401||r.status===403){setManifest(null);setError(t.management_access_denied);}
  else if(r.status===409||r.status===429)setError(t.static_conflict);
  else setError(t.static_unknown);
  }catch{setError(t.static_unknown);}finally{setBusy(false);setRevision(n=>n+1);}
 }
 async function fileRequest(command:FileCommand):Promise<Manifest|null>{
  if(busy||loading||!selected)return null;
  setBusy(true);setError('');setNotice('');
  try{const read=command.action==='read'||command.action==='archive';const r=await fetch(endpoint(read?'read':'edit'),{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'X-CSRF-Token':session.csrf_token,'Content-Type':'application/json'},body:JSON.stringify(command),signal:AbortSignal.timeout(70000)});
  if(r.ok){const result=await r.json() as Manifest;if(!read){setManifest(result);setNotice(t.fm_saved);}return result;}
  if(r.status===400||r.status===413||r.status===415)setError(t.fm_invalid);else if(r.status===401||r.status===403){setManifest(null);setError(t.management_access_denied);}else if(r.status===409||r.status===429)setError(t.static_conflict);else setError(t.static_unknown);
  return null;}catch{setError(t.static_unknown);return null;}finally{setBusy(false);}
 }
 return <section className="mt-6 space-y-4 rounded-xl border border-border bg-surface p-4 sm:p-5"><h2 className="flex items-center gap-2 font-semibold"><FolderOpen className="text-accent" size={20}/>{t.static_title}</h2><p className="text-sm text-muted">{admin?t.static_scope:t.static_tenant_scope}</p>
 <RolePicker label={t.static_domain} value={selected} options={[{value:'',label:t.static_choose},...domains.map(d=>({value:d,label:d}))]} onChange={v=>{if(v===selected)return;setDomain(v);setManifest(null);setFile(null);setError('');setNotice('');setLoading(false);if(picker.current)picker.current.value='';}} disabled={busy||loading}/>
 {selected&&<><div className="flex flex-wrap items-center gap-3"><input ref={picker} type="file" accept=".zip,application/zip" className="hidden" aria-label={t.static_zip} disabled={busy} onChange={e=>{const f=e.target.files?.[0]??null;setNotice('');if(f&&(!f.name.toLowerCase().endsWith('.zip')||f.size===0||f.size>8*1024*1024)){setFile(null);setError(t.static_invalid);e.target.value='';}else{setError('');setFile(f);}}}/><button type="button" className={secondaryClass} disabled={busy} onClick={()=>picker.current?.click()}><Upload size={16} className="me-2 inline"/>{t.static_zip}</button><span className="break-all text-sm text-muted">{file?`${file.name} (${sizeText(file.size)})`:t.static_no_file}</span></div><p className="text-xs text-muted">{t.static_help}</p><div className="flex flex-wrap items-center gap-2"><button className={primaryClass} type="button" disabled={busy||loading||!manifest||!file} onClick={()=>setConfirm('publish')}>{t.static_publish}</button>{admin&&<button type="button" className={secondaryClass} disabled={busy||loading||!manifest?.backup_available} onClick={()=>setConfirm('restore')}><Undo2 size={16} className="me-2 inline"/>{t.static_restore}</button>}<button type="button" className={secondaryClass} disabled={busy||loading} onClick={()=>{setError('');setRevision(n=>n+1);}}>{t.sites_refresh}</button></div><Feedback error={error} notice={notice}/>{(busy||loading)&&<p role="status" className="text-sm text-muted">{t.static_working}</p>}
 {manifest&&<><p className="text-sm text-muted">{manifest.files.length} {t.static_files} · {sizeText(manifest.total_bytes)} {admin?`· ${manifest.backup_available?t.static_backup_available:t.static_no_backup}`:''}</p><p className="text-xs text-muted">{t.fm_scope}</p><StaticFileManager key={selected} manifest={manifest} disabled={busy||loading} error={error} request={fileRequest}/><a href={`https://${selected}:8444/`} target="_blank" rel="noopener noreferrer" className="inline-block text-sm font-medium text-accent underline">{t.static_open}</a></>}
 </>}{confirm&&<ConfirmDialog title={confirm==='publish'?t.static_publish:t.static_restore} onCancel={()=>setConfirm(null)} onConfirm={()=>void execute(confirm)}>{selected}: {confirm==='publish'?t.static_publish_confirm:t.static_restore_confirm}</ConfirmDialog>}</section>;
}
