import {useEffect,useRef,useState} from 'react';
import {ArrowUp,ChevronRight,FolderOpen,RefreshCw,Upload,Undo2} from 'lucide-react';
import t from './locales/en.json';
import {Feedback,ConfirmDialog,primaryClass,secondaryClass} from './Controls';
import type {Identity} from './identity';
import {StaticFileManager,sizeText,type StaticManifest as Manifest,type FileCommand} from './StaticFileManager';

export function StaticPublisher({session,domain,homeLabel,onBack,onRefreshHome}:{session:Identity;domain:string;homeLabel:string;onBack:()=>void;onRefreshHome:()=>void}){
  const [file,setFile]=useState<File|null>(null),[manifest,setManifest]=useState<Manifest|null>(null),[busy,setBusy]=useState(false),[loading,setLoading]=useState(true),[error,setError]=useState(''),[notice,setNotice]=useState(''),[confirm,setConfirm]=useState<'publish'|'restore'|null>(null),[revision,setRevision]=useState(0),[tools,setTools]=useState(false);
  const picker=useRef<HTMLInputElement>(null),pending=useRef(false);
  const admin=session.role==='admin';
  const prefix=admin?'/api/v1/admin/preview-sites':'/api/v1/account/files';
  const endpoint=(op:string)=>`${prefix}${!admin&&op==='files'?'':'/'+op}?domain=${encodeURIComponent(domain)}`;
  useEffect(()=>{
    const c=new AbortController();setLoading(true);setManifest(null);setError('');
    fetch(endpoint('files'),{cache:'no-store',credentials:'same-origin',signal:c.signal}).then(async r=>{if(!r.ok)throw Error(r.status===401||r.status===403?t.management_access_denied:t.static_list_error);return await r.json() as Manifest;}).then(v=>{if(!c.signal.aborted)setManifest(v);}).catch(e=>{if(!c.signal.aborted)setError(e instanceof Error?e.message:t.static_list_error);}).finally(()=>{if(!c.signal.aborted)setLoading(false);});
    return()=>c.abort();
  },[domain,revision,prefix]);
  function errorFor(r:Response,fileOperation:boolean){
    if(r.status===400||r.status===413||r.status===415)return fileOperation?t.fm_invalid:t.static_invalid;
    if(r.status===401||r.status===403){setManifest(null);return t.management_access_denied;}
    if(r.status===409||r.status===429)return t.static_conflict;
    return t.static_unknown;
  }
  async function execute(op:'publish'|'restore'){
    if(pending.current||loading||(op==='publish'&&!file)||(op==='restore'&&!admin))return;
    pending.current=true;setConfirm(null);setBusy(true);setError('');setNotice('');
    try{
      const headers:Record<string,string>={'X-CSRF-Token':session.csrf_token};if(op==='publish')headers['Content-Type']='application/zip';
      const r=await fetch(endpoint(op),{method:'POST',credentials:'same-origin',cache:'no-store',headers,body:op==='publish'?file:undefined,signal:AbortSignal.timeout(70000)});
      if(r.ok){setManifest(await r.json() as Manifest);setNotice(op==='publish'?t.static_published:t.static_restored);setFile(null);if(picker.current)picker.current.value='';}
      else setError(errorFor(r,false));
    }catch{setError(t.static_unknown);}finally{pending.current=false;setBusy(false);}
  }
  async function fileRequest(command:FileCommand):Promise<Manifest|null>{
    if(pending.current||loading||!manifest)return null;
    pending.current=true;setBusy(true);setError('');setNotice('');
    try{
      const read=command.action==='read'||command.action==='archive';
      const r=await fetch(endpoint(read?'read':'edit'),{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'X-CSRF-Token':session.csrf_token,'Content-Type':'application/json'},body:JSON.stringify(command),signal:AbortSignal.timeout(70000)});
      if(r.ok){const result=await r.json() as Manifest;if(!read){setManifest(result);setNotice(t.fm_saved);}return result;}
      setError(errorFor(r,true));return null;
    }catch{setError(t.static_unknown);return null;}finally{pending.current=false;setBusy(false);}
  }
  const disabled=busy||loading||!!confirm;
  return <section className="min-w-0 space-y-4 rounded-xl border border-border bg-surface p-3 sm:p-4">
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-3">
      <div className="flex min-w-0 flex-wrap items-center gap-2 text-sm font-medium">
        <button type="button" className={secondaryClass} disabled={disabled} onClick={onBack} aria-label="Back to account home"><ArrowUp size={16}/></button>
        <button type="button" className="break-all text-accent hover:underline" disabled={disabled} onClick={onBack}>{homeLabel}</button>
        <ChevronRight size={15} className="shrink-0 text-muted"/><FolderOpen size={17} className="shrink-0 text-accent"/><span className="break-all">{domain}</span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button className={secondaryClass} disabled={disabled} onClick={onRefreshHome}><RefreshCw size={15} className="me-1 inline"/>{t.fm_refresh_websites}</button>
        <button type="button" className={secondaryClass} disabled={disabled} aria-expanded={tools} onClick={()=>setTools(v=>!v)}>Website tools</button>
        <a href={`https://${domain}:8444/`} target="_blank" rel="noopener noreferrer" className="text-sm font-medium text-accent hover:underline">Open website</a>
      </div>
    </div>
    {tools&&<div className="space-y-3 rounded-lg border border-border bg-bg p-3">
      <div className="flex flex-wrap items-center gap-2">
        <input ref={picker} type="file" accept=".zip,application/zip" className="hidden" aria-label={t.static_zip} disabled={disabled} onChange={e=>{const f=e.target.files?.[0]??null;setNotice('');if(f&&(!f.name.toLowerCase().endsWith('.zip')||f.size===0||f.size>8*1024*1024)){setFile(null);setError(t.static_invalid);e.target.value='';}else{setError('');setFile(f);}}}/>
        <button type="button" className={secondaryClass} disabled={disabled} onClick={()=>picker.current?.click()}><Upload size={16} className="me-2 inline"/>{t.static_zip}</button>
        <span className="break-all text-sm text-muted">{file?`${file.name} (${sizeText(file.size)})`:t.static_no_file}</span>
        <button type="button" className={primaryClass} disabled={disabled||!manifest||!file} onClick={()=>setConfirm('publish')}>{t.static_publish}</button>
        {admin&&<button type="button" className={secondaryClass} disabled={disabled||!manifest?.backup_available} onClick={()=>setConfirm('restore')}><Undo2 size={16} className="me-2 inline"/>{t.static_restore}</button>}
      </div>
      <p className="text-xs text-muted">{t.static_help}</p>
      <button type="button" className={secondaryClass} disabled={disabled} onClick={()=>setRevision(n=>n+1)}>{t.sites_refresh}</button>
    </div>}
    <Feedback error={error} notice={notice}/>
    {(busy||loading)&&<p role="status" className="text-sm text-muted">{t.static_working}</p>}
    {manifest&&<><StaticFileManager key={domain} manifest={manifest} disabled={disabled} error={error} request={fileRequest}/><p className="text-xs text-muted">{manifest.files.length} {t.static_files} · {sizeText(manifest.total_bytes)} · Static content only</p></>}
    {confirm&&<ConfirmDialog title={confirm==='publish'?t.static_publish:t.static_restore} onCancel={()=>setConfirm(null)} onConfirm={()=>void execute(confirm)}>{domain}: {confirm==='publish'?t.static_publish_confirm:t.static_restore_confirm}</ConfirmDialog>}
  </section>;
}
