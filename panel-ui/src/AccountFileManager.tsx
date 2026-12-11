import {useEffect,useRef,useState} from 'react';
import {Archive,ArrowUp,Check,ChevronRight,Copy,Download,Eye,EyeOff,File,FilePenLine,FilePlus,Folder,FolderPlus,Home,KeyRound,Move,PenLine,RefreshCw,RotateCcw,Trash2,Upload} from 'lucide-react';
import {ConfirmDialog,Feedback,Field,fieldClass,primaryClass,secondaryClass} from './Controls';
import {FileEditor} from './FileEditor';
import {sizeText} from './StaticFileManager';
import type {Identity} from './identity';
import t from './locales/en.json';

type Entry = {name:string;path:string;is_dir:boolean;size:number;mode:string;mtime:number};
type TrashItem = {id:string;name:string;original_path:string;deleted_at:string;is_dir:boolean;size:number};
type ListResponse = {status:string;home:string;path:string;entries:Entry[];trash_count:number};

const parentOf = (p:string) => p.split('/').slice(0,-1).join('/');
const joinPath = (dir:string,name:string) => dir?`${dir}/${name}`:name;

export function AccountFileManager({session,accountId,accountLabel,onBack}:{session:Identity;accountId:number;accountLabel:string;onBack?:()=>void}){
  const admin = session.role === 'admin';
  const base = admin ? '/api/v1/admin/hosting/home-files' : '/api/v1/account/home-files';
  const qs = (params:Record<string,string>) => {
    const u = new URLSearchParams(params);
    if (admin) u.set('account_id', String(accountId));
    return u.toString();
  };

  const [cwd,setCwd] = useState('');
  const [homePath,setHomePath] = useState(`/home/bcacct-${accountId}`);
  const [entries,setEntries] = useState<Entry[]>([]);
  const [trashCount,setTrashCount] = useState(0);
  const [trashView,setTrashView] = useState(false);
  const [trashItems,setTrashItems] = useState<TrashItem[]>([]);
  const [showHidden,setShowHidden] = useState(false);
  const [filter,setFilter] = useState('');
  const [selected,setSelected] = useState<string[]>([]);
  const [loading,setLoading] = useState(true);
  const [busy,setBusy] = useState(false);
  const [drag,setDrag] = useState(false);
  const [error,setError] = useState('');
  const [notice,setNotice] = useState('');
  const [rev,setRev] = useState(0);
  const [editor,setEditor] = useState<{path:string;value:string}|null>(null);
  const [dialog,setDialog] = useState<{kind:'mkdir'|'create'|'rename'|'move'|'copy'|'chmod'|'compress'|'extract'|'trash'|'delete'|'empty_trash';paths:string[]}|null>(null);
  const [inputVal,setInputVal] = useState('');
  const uploadRef = useRef<HTMLInputElement>(null);

  useEffect(()=>{
    const c = new AbortController();
    setLoading(true);setError('');
    if (trashView) {
      fetch(`${base}/op?${qs({})}`,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token},body:JSON.stringify({action:'list_trash'}),signal:c.signal})
        .then(async r=>{if(!r.ok)throw Error();return await r.json() as {items:TrashItem[]};})
        .then(v=>{if(!c.signal.aborted){setTrashItems(v.items??[]);setTrashCount((v.items??[]).length);}})
        .catch(()=>{if(!c.signal.aborted)setError('Failed to load Trash.');})
        .finally(()=>{if(!c.signal.aborted)setLoading(false);});
    } else {
      fetch(`${base}/list?${qs({path:cwd,hidden:showHidden?'1':'0'})}`,{credentials:'same-origin',cache:'no-store',signal:c.signal})
        .then(async r=>{if(!r.ok){const b=await r.json().catch(()=>({})) as {status?:string};throw Error(b.status||'Failed to list directory.');}return await r.json() as ListResponse;})
        .then(v=>{if(!c.signal.aborted){setEntries(v.entries??[]);setHomePath(v.home||`/home/bcacct-${accountId}`);setTrashCount(v.trash_count??0);setSelected([]);}})
        .catch(e=>{if(!c.signal.aborted){setEntries([]);setError(e instanceof Error?e.message:'Failed to list directory.');}})
        .finally(()=>{if(!c.signal.aborted)setLoading(false);});
    }
    return()=>c.abort();
  },[base,accountId,cwd,showHidden,trashView,rev,session.csrf_token]);

  async function runOp(payload:Record<string,unknown>, okMsg:string){
    setBusy(true);setError('');setNotice('');
    try{
      const r = await fetch(`${base}/op?${qs({})}`,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token},body:JSON.stringify(payload),signal:AbortSignal.timeout(115000)});
      const data = await r.json().catch(()=>({})) as {status?:string};
      if(!r.ok){setError(data.status||'Operation failed.');return false;}
      setNotice(okMsg);setRev(n=>n+1);return true;
    }catch{setError('Operation failed.');return false;}finally{setBusy(false);}
  }

  async function handleUploads(files:File[]){
    if(!files.length||busy)return;
    setBusy(true);setError('');setNotice('');
    let uploaded = 0;
    try{
      for(const f of files){
        const target = joinPath(cwd, f.name);
        const r = await fetch(`${base}/upload?${qs({path:target})}`,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/octet-stream','X-CSRF-Token':session.csrf_token},body:f,signal:AbortSignal.timeout(115000)});
        if(!r.ok){const d=await r.json().catch(()=>({})) as {status?:string};setError(`Upload failed for ${f.name}: ${d.status||r.status}`);break;}
        uploaded++;
      }
      if(uploaded>0){setNotice(`Uploaded ${uploaded} file${uploaded===1?'':'s'}.`);setRev(n=>n+1);}
    }catch{setError('Upload failed.');}finally{setBusy(false);}
  }

  async function openEditor(path:string){
    setBusy(true);setError('');setNotice('');
    try{
      const r = await fetch(`${base}/read?${qs({path})}`,{credentials:'same-origin',cache:'no-store'});
      const data = await r.json().catch(()=>({})) as {status?:string;content?:string};
      if(!r.ok||data.content===undefined){setError(data.status||'Cannot edit this file.');return;}
      setEditor({path,value:data.content});
    }catch{setError('Failed to read file.');}finally{setBusy(false);}
  }

  async function saveEditor(value:string){
    if(!editor)return false;
    const ok = await runOp({action:'write',path:editor.path,content:value}, `Saved ${editor.path}.`);
    if(ok)setEditor(null);
    return ok;
  }

  function openDialog(kind:NonNullable<typeof dialog>['kind'], paths=selected){
    setError('');setNotice('');
    if(kind==='rename') setInputVal(paths[0]?.split('/').pop()||'');
    else if(kind==='move'||kind==='copy') setInputVal(cwd);
    else if(kind==='chmod') setInputVal(entries.find(e=>e.path===paths[0])?.mode||'0644');
    else if(kind==='compress') setInputVal(joinPath(cwd,'archive.zip'));
    else if(kind==='extract') setInputVal(cwd);
    else setInputVal('');
    setDialog({kind,paths});
  }

  async function confirmDialog(){
    if(!dialog)return;
    const d = dialog;setDialog(null);
    if(d.kind==='mkdir') await runOp({action:'mkdir',path:joinPath(cwd,inputVal.trim())},'Folder created.');
    else if(d.kind==='create') await runOp({action:'create',path:joinPath(cwd,inputVal.trim()),content:''},'File created.');
    else if(d.kind==='rename') await runOp({action:'rename',path:d.paths[0],destination:joinPath(parentOf(d.paths[0]),inputVal.trim())},'Renamed.');
    else if(d.kind==='move'){for(const p of d.paths)await runOp({action:'move',path:p,destination:joinPath(inputVal.trim(),p.split('/').pop()||'')},'Moved.');}
    else if(d.kind==='copy'){for(const p of d.paths)await runOp({action:'copy',path:p,destination:joinPath(inputVal.trim(),p.split('/').pop()||'')},'Copied.');}
    else if(d.kind==='chmod') await runOp({action:'chmod',path:d.paths[0],mode:inputVal.trim()},'Permissions updated.');
    else if(d.kind==='compress') await runOp({action:'compress',paths:d.paths,destination:inputVal.trim()},'Archive created.');
    else if(d.kind==='extract') await runOp({action:'extract',path:d.paths[0],destination:inputVal.trim()},'Archive extracted.');
    else if(d.kind==='trash') await runOp({action:'trash',paths:d.paths},'Moved to Trash.');
    else if(d.kind==='delete') await runOp({action:'delete',paths:d.paths},'Permanently deleted.');
    else if(d.kind==='empty_trash') await runOp({action:'delete',empty_trash:true},'Trash emptied.');
  }

  const rows = entries.filter(e=>!filter||e.name.toLowerCase().includes(filter.toLowerCase()));
  const single = selected.length===1?entries.find(e=>e.path===selected[0]):undefined;
  const blocked = busy||loading||!!dialog||!!editor;

  return <section aria-label="Account file manager" className="min-w-0 space-y-4 rounded-xl border border-border bg-surface p-3 sm:p-4"
    onDragOver={e=>{if(!blocked&&!trashView&&e.dataTransfer.types.includes('Files')){e.preventDefault();setDrag(true);}}}
    onDragLeave={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node|null))setDrag(false);}}
    onDrop={e=>{e.preventDefault();setDrag(false);if(!blocked&&!trashView)void handleUploads(Array.from(e.dataTransfer.files));}}>
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
      <div className="flex min-w-0 flex-wrap items-center gap-2 text-sm font-medium">
        {onBack&&<button type="button" className={secondaryClass} disabled={blocked} onClick={onBack} aria-label="Back to accounts"><ArrowUp size={16}/></button>}
        <Home size={17} className="shrink-0 text-accent"/>
        <button type="button" className="text-accent hover:underline" disabled={blocked} onClick={()=>{setTrashView(false);setCwd('');}}>{accountLabel} ({homePath})</button>
        {!trashView&&cwd&&cwd.split('/').map((part,i)=><span key={i} className="flex items-center gap-1"><ChevronRight size={14} className="text-muted"/><button type="button" className="hover:underline" disabled={blocked} onClick={()=>setCwd(cwd.split('/').slice(0,i+1).join('/'))}>{part}</button></span>)}
        {trashView&&<span className="flex items-center gap-1"><ChevronRight size={14} className="text-muted"/><span>Trash</span></span>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className={secondaryClass} disabled={blocked} onClick={()=>setTrashView(v=>!v)}><Trash2 size={15} className="me-1 inline"/>{trashView?'Back to Home':`Trash (${trashCount})`}</button>
        <button type="button" className={secondaryClass} disabled={blocked} onClick={()=>setRev(n=>n+1)}><RefreshCw size={15} className="me-1 inline"/>Refresh</button>
      </div>
    </div>

    {!trashView&&<div className="flex flex-wrap items-center gap-2">
      <button type="button" className={secondaryClass} disabled={blocked||!cwd} onClick={()=>setCwd(parentOf(cwd))} aria-label="Parent folder"><ArrowUp size={16}/></button>
      <button type="button" className={secondaryClass} disabled={blocked} onClick={()=>openDialog('mkdir',[])}><FolderPlus size={16} className="me-1 inline"/>{t.fm_mkdir}</button>
      <button type="button" className={secondaryClass} disabled={blocked} onClick={()=>openDialog('create',[])}><FilePlus size={16} className="me-1 inline"/>{t.fm_create}</button>
      <input ref={uploadRef} type="file" multiple className="hidden" aria-label={t.fm_upload} disabled={blocked} onChange={e=>{const fs=Array.from(e.target.files??[]);e.target.value='';void handleUploads(fs);}}/>
      <button type="button" className={primaryClass} disabled={blocked} onClick={()=>uploadRef.current?.click()}><Upload size={16} className="me-1 inline"/>{t.fm_upload}</button>
      <button type="button" className={secondaryClass} aria-pressed={showHidden} disabled={blocked} onClick={()=>setShowHidden(v=>!v)}>{showHidden?<EyeOff size={15} className="me-1 inline"/>:<Eye size={15} className="me-1 inline"/>}{showHidden?t.fm_hide_hidden:t.fm_show_hidden}</button>
      <input aria-label={t.fm_search} placeholder={t.fm_search} className={`${fieldClass} !w-auto min-w-0 flex-1`} value={filter} onChange={e=>setFilter(e.target.value)} disabled={blocked}/>
    </div>}

    {!trashView&&selected.length>0&&<div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-bg p-2">
      {single&&!single.is_dir&&<button type="button" className={secondaryClass} disabled={blocked} onClick={()=>void openEditor(single.path)}><FilePenLine size={15} className="me-1 inline"/>Edit</button>}
      {single&&!single.is_dir&&<a href={`${base}/download?${qs({path:single.path})}`} className={secondaryClass}><Download size={15} className="me-1 inline"/>Download</a>}
      {single&&<button type="button" className={secondaryClass} disabled={blocked} onClick={()=>openDialog('rename')}><PenLine size={15} className="me-1 inline"/>Rename</button>}
      {single&&<button type="button" className={secondaryClass} disabled={blocked} onClick={()=>openDialog('chmod')}><KeyRound size={15} className="me-1 inline"/>Permissions</button>}
      <button type="button" className={secondaryClass} disabled={blocked} onClick={()=>openDialog('copy')}><Copy size={15} className="me-1 inline"/>Copy</button>
      <button type="button" className={secondaryClass} disabled={blocked} onClick={()=>openDialog('move')}><Move size={15} className="me-1 inline"/>Move</button>
      <button type="button" className={secondaryClass} disabled={blocked} onClick={()=>openDialog('compress')}><Archive size={15} className="me-1 inline"/>Compress</button>
      {single&&!single.is_dir&&single.name.toLowerCase().endsWith('.zip')&&<button type="button" className={secondaryClass} disabled={blocked} onClick={()=>openDialog('extract')}><Archive size={15} className="me-1 inline"/>Extract</button>}
      <button type="button" className={`${secondaryClass} text-danger`} disabled={blocked} onClick={()=>openDialog('trash')}><Trash2 size={15} className="me-1 inline"/>Trash</button>
      <button type="button" className={`${secondaryClass} text-danger`} disabled={blocked} onClick={()=>openDialog('delete')}>Delete permanently</button>
    </div>}

    <Feedback error={error} notice={notice}/>
    {(loading||busy)&&<p role="status" className="text-sm text-muted">Working...</p>}

    {!trashView&&<div className={`overflow-x-auto rounded-lg border ${drag?'border-accent bg-accent-soft':'border-border'}`}>
      <table className="w-full text-start text-sm">
        <thead className="bg-bg text-muted"><tr>
          <th className="p-3 w-10"><span className="sr-only">Select</span></th>
          <th scope="col" className="p-3 text-start">{t.fm_name}</th>
          <th scope="col" className="p-3 text-end">{t.static_size}</th>
          <th scope="col" className="p-3 text-start">Permissions</th>
        </tr></thead>
        <tbody>
          {rows.map(r=><tr key={r.path} className={`border-t border-border ${selected.includes(r.path)?'bg-accent-soft':'hover:bg-bg'}`}>
            <td className="p-3"><button type="button" role="checkbox" aria-label={`Select ${r.name}`} aria-checked={selected.includes(r.path)} disabled={blocked} onClick={()=>setSelected(v=>v.includes(r.path)?v.filter(x=>x!==r.path):[...v,r.path])} className="grid h-5 w-5 place-items-center rounded border border-border text-accent">{selected.includes(r.path)&&<Check size={14}/>}</button></td>
            <td className="p-3"><button type="button" disabled={blocked} onClick={()=>r.is_dir?setCwd(r.path):setSelected([r.path])} onDoubleClick={()=>{if(!r.is_dir)void openEditor(r.path);}} className="flex items-center gap-2 break-all text-start font-medium hover:underline">{r.is_dir?<Folder size={17} className="shrink-0 text-accent"/>:<File size={17} className="shrink-0 text-muted"/>}{r.name}</button></td>
            <td className="whitespace-nowrap p-3 text-end text-muted">{r.is_dir?'—':sizeText(r.size)}</td>
            <td className="whitespace-nowrap p-3 font-mono text-xs text-muted">{r.mode}</td>
          </tr>)}
          {!loading&&rows.length===0&&<tr><td colSpan={4} className="p-6 text-center text-muted">{t.fm_empty}</td></tr>}
        </tbody>
      </table>
    </div>}

    {trashView&&<div className="space-y-3">
      <div className="flex justify-end"><button type="button" className={`${secondaryClass} text-danger`} disabled={blocked||trashItems.length===0} onClick={()=>openDialog('empty_trash',[])}>Empty Trash</button></div>
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-start text-sm">
          <thead className="bg-bg text-muted"><tr><th className="p-3 text-start">Name</th><th className="p-3 text-start">Original path</th><th className="p-3 text-end">Actions</th></tr></thead>
          <tbody>
            {trashItems.map(item=><tr key={item.id} className="border-t border-border">
              <td className="p-3 font-medium">{item.name}</td>
              <td className="break-all p-3 text-muted">/{item.original_path}</td>
              <td className="whitespace-nowrap p-3 text-end space-x-2">
                <button type="button" className={secondaryClass} disabled={blocked} onClick={()=>void runOp({action:'restore_trash',trash_id:item.id},`Restored ${item.name}.`)}><RotateCcw size={14} className="me-1 inline"/>Restore</button>
                <button type="button" className={`${secondaryClass} text-danger`} disabled={blocked} onClick={()=>void runOp({action:'delete',trash_id:item.id},`Deleted ${item.name}.`)}>Delete</button>
              </td>
            </tr>)}
            {!loading&&trashItems.length===0&&<tr><td colSpan={3} className="p-6 text-center text-muted">Trash is empty.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>}

    <p className="text-xs text-muted">{trashView?`${trashItems.length} items in Trash`:`${rows.length} items · Drop files here to upload (up to 64 MiB)`}</p>

    {editor&&<FileEditor key={editor.path} path={editor.path} initial={editor.value} busy={busy} stale={false} error={error} onClose={()=>setEditor(null)} onSave={saveEditor}/>}
    {dialog&&<ConfirmDialog title={dialog.kind.replace('_',' ')} onCancel={()=>setDialog(null)} onConfirm={()=>void confirmDialog()}>
      <div className="space-y-3">
        {dialog.paths.length>0&&<p className="break-all text-sm">{dialog.paths.join(', ')}</p>}
        {['mkdir','create','rename','move','copy','chmod','compress','extract'].includes(dialog.kind)&&<Field label={dialog.kind==='chmod'?'Octal permissions (e.g. 0644, 0755)':dialog.kind==='move'||dialog.kind==='copy'||dialog.kind==='extract'?'Destination folder (relative to Home)':dialog.kind==='compress'?'Archive path (.zip)':'Name'} value={inputVal} onChange={setInputVal}/>}
      </div>
    </ConfirmDialog>}
  </section>;
}
