import {useEffect,useRef,useState} from 'react';
import {FolderOpen,Upload,Undo2} from 'lucide-react';
import t from './locales/en.json';
import {RolePicker,Feedback,ConfirmDialog,primaryClass,secondaryClass} from './Controls';
import type {Identity} from './identity';

type Manifest={status:string;files:{path:string;size:number}[];total_bytes:number;backup_available:boolean};
function sizeText(n:number){return n<1024?`${n} B`:n<1048576?`${(n/1024).toFixed(1)} KiB`:`${(n/1048576).toFixed(2)} MiB`;}
export function StaticPublisher({session,domains}:{session:Identity;domains:string[]}){
 const [domain,setDomain]=useState(''),[file,setFile]=useState<File|null>(null),[manifest,setManifest]=useState<Manifest|null>(null),[busy,setBusy]=useState(false),[loading,setLoading]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[confirm,setConfirm]=useState<'publish'|'restore'|null>(null),[revision,setRevision]=useState(0);
 const picker=useRef<HTMLInputElement>(null);
 const selected=domains.includes(domain)?domain:'';
 const endpoint=(op:string)=>`/api/v1/admin/preview-sites/${op}?domain=${encodeURIComponent(selected)}`;
 useEffect(()=>{setManifest(null);if(!selected)return;const c=new AbortController();setLoading(true);fetch(`/api/v1/admin/preview-sites/files?domain=${encodeURIComponent(selected)}`,{cache:'no-store',credentials:'same-origin',signal:c.signal}).then(async r=>{if(!r.ok)throw Error();return await r.json() as Manifest;}).then(v=>{if(!c.signal.aborted)setManifest(v);}).catch(()=>{if(!c.signal.aborted)setError(t.static_list_error);}).finally(()=>{if(!c.signal.aborted)setLoading(false);});return()=>c.abort();},[selected,revision]);
 async function execute(op:'publish'|'restore'){
  if(busy||!selected||(op==='publish'&&!file))return;
  setConfirm(null);setBusy(true);setError('');setNotice('');
  try{const headers:Record<string,string>={'X-CSRF-Token':session.csrf_token};if(op==='publish')headers['Content-Type']='application/zip';const r=await fetch(endpoint(op),{method:'POST',credentials:'same-origin',cache:'no-store',headers,body:op==='publish'?file:undefined,signal:AbortSignal.timeout(70000)});
  if(r.ok){setManifest(await r.json() as Manifest);setNotice(op==='publish'?t.static_published:t.static_restored);setFile(null);if(picker.current)picker.current.value='';}
  else if(r.status===400||r.status===413||r.status===415)setError(t.static_invalid);
  else if(r.status===401||r.status===403)setError(t.management_access_denied);
  else if(r.status===409||r.status===429)setError(t.static_conflict);
  else setError(t.static_unknown);
  }catch{setError(t.static_unknown);}finally{setBusy(false);setRevision(n=>n+1);}
 }
 return <section className="mt-6 space-y-4 rounded-xl border border-border bg-surface p-5"><h2 className="flex items-center gap-2 font-semibold"><FolderOpen className="text-accent" size={20}/>{t.static_title}</h2><p className="text-sm text-muted">{t.static_scope}</p>
 <RolePicker label={t.static_domain} value={selected} options={[{value:'',label:t.static_choose},...domains.map(d=>({value:d,label:d}))]} onChange={v=>{setDomain(v);setFile(null);setError('');setNotice('');setLoading(false);if(picker.current)picker.current.value='';}} disabled={busy}/>
 {selected&&<><div className="flex flex-wrap items-center gap-3"><input ref={picker} type="file" accept=".zip,application/zip" className="hidden" aria-label={t.static_zip} disabled={busy} onChange={e=>{const f=e.target.files?.[0]??null;setNotice('');if(f&&(!f.name.toLowerCase().endsWith('.zip')||f.size===0||f.size>8*1024*1024)){setFile(null);setError(t.static_invalid);e.target.value='';}else{setError('');setFile(f);}}}/><button type="button" className={secondaryClass} disabled={busy} onClick={()=>picker.current?.click()}><Upload size={16} className="me-2 inline"/>{t.static_zip}</button><span className="break-all text-sm text-muted">{file?`${file.name} (${sizeText(file.size)})`:t.static_no_file}</span></div><p className="text-xs text-muted">{t.static_help}</p><div className="flex flex-wrap items-center gap-2"><button className={primaryClass} type="button" disabled={busy||loading||!manifest||!file} onClick={()=>setConfirm('publish')}>{t.static_publish}</button><button type="button" className={secondaryClass} disabled={busy||loading||!manifest?.backup_available} onClick={()=>setConfirm('restore')}><Undo2 size={16} className="me-2 inline"/>{t.static_restore}</button><button type="button" className={secondaryClass} disabled={busy||loading} onClick={()=>{setError('');setRevision(n=>n+1);}}>{t.sites_refresh}</button></div><Feedback error={error} notice={notice}/>{(busy||loading)&&<p role="status" className="text-sm text-muted">{t.static_working}</p>}
 {manifest&&<><p className="text-sm text-muted">{manifest.files.length} {t.static_files} · {sizeText(manifest.total_bytes)} · {manifest.backup_available?t.static_backup_available:t.static_no_backup}</p><div className="max-h-72 overflow-auto"><table className="w-full text-start text-sm"><thead className="text-muted"><tr><th className="p-2 text-start" scope="col">{t.static_path}</th><th className="p-2 text-end" scope="col">{t.static_size}</th></tr></thead><tbody>{manifest.files.map(f=><tr key={f.path} className="border-t border-border"><td className="break-all p-2">{f.path}</td><td className="whitespace-nowrap p-2 text-end text-muted">{sizeText(f.size)}</td></tr>)}</tbody></table></div><a href={`https://${selected}:8444/`} target="_blank" rel="noopener noreferrer" className="inline-block text-sm font-medium text-accent underline">{t.static_open}</a></>}
 </>}{confirm&&<ConfirmDialog title={confirm==='publish'?t.static_publish:t.static_restore} onCancel={()=>setConfirm(null)} onConfirm={()=>void execute(confirm)}>{selected}: {confirm==='publish'?t.static_publish_confirm:t.static_restore_confirm}</ConfirmDialog>}</section>;
}
