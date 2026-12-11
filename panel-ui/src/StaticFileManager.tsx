import {useEffect,useRef,useState} from 'react';
import {Folder,FolderOpen,File,Download,FilePenLine,Upload,FolderPlus,FilePlus,Copy,Move,Trash2,ArrowUp,Home,Check,Archive,ChevronRight,PenLine} from 'lucide-react';
import {Field,Feedback,ConfirmDialog,fieldClass,primaryClass,secondaryClass} from './Controls';
import t from './locales/en.json';

export type StaticManifest={status:string;files:{path:string;size:number}[];directories:string[];revision:string;total_bytes:number;backup_available:boolean;content?:string};
type Operation={action:'mkdir'|'create'|'replace'|'delete'|'move'|'copy'|'extract';path:string;content?:string;destination?:string};
export type FileCommand=(Operation|{action:'read';path:string}|{action:'archive';paths:string[]}|{action:'batch';commands:Operation[]})&{revision:string};
const maxUpload=1024*1024,maxDownload=8*1024*1024,maxText=256*1024,maxBatch=16;
const textTypes=/\.(html|css|js|txt|svg)$/;
const fileTypes=/\.(html|css|js|png|jpg|jpeg|gif|webp|ico|svg|woff|woff2|txt)$/;
const parent=(p:string)=>p.split('/').slice(0,-1).join('/');
const name=(p:string)=>p.split('/').pop()||'';
const join=(p:string,n:string)=>p?`${p}/${n}`:n;
function validPath(value:string,directory=false){const pieces=value.split('/');return value.length<=240&&pieces.length<=8&&pieces.every(p=>/^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/.test(p))&&(directory||fileTypes.test(value));}
export function sizeText(n:number){return n<1024?`${n} B`:n<1048576?`${(n/1024).toFixed(1)} KiB`:`${(n/1048576).toFixed(2)} MiB`;}
function encode(bytes:Uint8Array){let out='';for(let i=0;i<bytes.length;i+=8192)out+=String.fromCharCode(...bytes.subarray(i,i+8192));return btoa(out);}
function decode(content:string){return Uint8Array.from(atob(content),c=>c.charCodeAt(0));}
function download(content:string,filename:string){const url=URL.createObjectURL(new Blob([decode(content)],{type:'application/octet-stream'}));const a=document.createElement('a');a.href=url;a.download=filename;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}
export function StaticFileManager({manifest,disabled,request}:{manifest:StaticManifest;disabled:boolean;request:(command:FileCommand)=>Promise<StaticManifest|null>}){
 const [cwd,setCwd]=useState(''),[selection,setSelection]=useState<string[]>([]),[filter,setFilter]=useState(''),[problem,setProblem]=useState(''),[working,setWorking]=useState(false),[drag,setDrag]=useState(false);
 const [editor,setEditor]=useState<{path:string;revision:string;value:string}|null>(null);
 const [dialog,setDialog]=useState<{kind:'mkdir'|'create'|'copy'|'move'|'rename'|'delete'|'upload'|'extract';revision:string;paths:string[];ops?:Operation[]}|null>(null),[target,setTarget]=useState('');
 const upload=useRef<HTMLInputElement>(null),extract=useRef<HTMLInputElement>(null);
 const dirs=new Set(manifest.directories),files=new Map(manifest.files.map(f=>[f.path,f.size]));
 const selected=selection.filter(p=>dirs.has(p)||files.has(p));
 const single=selected.length===1?selected[0]:'',chosen=files.get(single);
 const blocked=disabled||working||!!dialog||!!editor;
 // When restoring or deleting a parent, navigate to the nearest existing folder.
 useEffect(()=>{setCwd(p=>{while(p&&!manifest.directories.includes(p))p=parent(p);return p;});setSelection(v=>v.filter(p=>manifest.directories.includes(p)||manifest.files.some(f=>f.path===p)));},[manifest.revision]);
 function navigate(p:string){if(blocked)return;setCwd(p);setSelection([]);setFilter('');setProblem('');}
 function toggle(p:string){setSelection(v=>v.includes(p)?v.filter(x=>x!==p):v.length<maxBatch?[...v,p]:v);}
 async function run(cmd:FileCommand){setWorking(true);setProblem('');try{return await request(cmd);}finally{setWorking(false);}}
 function open(kind:NonNullable<typeof dialog>['kind']){setProblem('');setTarget(kind==='rename'?name(single):kind==='copy'||kind==='move'?cwd:'');setDialog({kind,revision:manifest.revision,paths:kind==='mkdir'||kind==='create'?[]:selected});}
 function batch(ops:Operation[],revision:string):FileCommand{return ops.length===1?{...ops[0],revision}:{action:'batch',commands:ops,revision};}
 async function apply(){if(!dialog)return;const d=dialog;let ops:Operation[]=[];
  if(d.revision!==manifest.revision){setProblem(t.fm_stale);return;}
  if(d.kind==='upload'||d.kind==='extract')ops=d.ops??[];
  else if(d.kind==='delete')ops=d.paths.map(path=>({action:'delete',path}));
  else if(d.kind==='mkdir'||d.kind==='create'||d.kind==='rename'){
   const path=join(d.kind==='rename'?parent(d.paths[0]):cwd,target);
   if(!target||target.includes('/')||!validPath(path,d.kind==='mkdir'||(d.kind==='rename'&&dirs.has(d.paths[0])))){setProblem(t.fm_path_required);return;}
   ops=d.kind==='rename'?[{action:'move',path:d.paths[0],destination:path}]:[{action:d.kind,path,...(d.kind==='create'?{content:''}:{})}];
  }else if(d.kind==='copy'||d.kind==='move'){
   if(target&&!dirs.has(target)){setProblem(t.fm_choose_folder);return;}
   ops=d.paths.map(path=>({action:d.kind==='copy'?'copy':'move',path,destination:join(target,name(path))}));
  }
  if(!ops.length)return;setDialog(null);const result=await run(batch(ops,d.revision));if(result)setSelection([]);
 }
 async function prepareUpload(input:File[],unzip=false){if(blocked||!input.length)return;setProblem('');
  const revision=manifest.revision,paths=input.map(f=>join(cwd,f.name));
  if(input.length>maxBatch||input.reduce((sum,f)=>sum+f.size,0)>maxUpload||(!unzip&&paths.some(p=>!validPath(p)))||(!unzip&&new Set(paths.map(p=>p.toLowerCase())).size!==paths.length)|| (unzip&&(input.length!==1||!input[0].name.toLowerCase().endsWith('.zip')))){setProblem(t.fm_upload_limit);return;}
  setWorking(true);try{const ops:Operation[]=await Promise.all(input.map(async(f,i)=>({action:unzip?'extract':files.has(paths[i])?'replace':'create',path:unzip?cwd:paths[i],content:encode(new Uint8Array(await f.arrayBuffer()))})));setDialog({kind:unzip?'extract':'upload',revision,paths:unzip?[input[0].name]:paths,ops});}catch{setProblem(t.fm_upload_limit);}finally{setWorking(false);}
 }
 async function read(edit:boolean){if(chosen===undefined)return;const result=await run({action:'read',path:single,revision:manifest.revision});if(result?.content===undefined)return;try{if(edit){const bytes=decode(result.content);if(bytes.length>maxText||bytes.includes(0))throw Error();setEditor({path:single,revision:result.revision,value:new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes)});}else download(result.content,name(single));}catch{setProblem(t.fm_text_invalid);}}
 async function zipDownload(){const result=await run({action:'archive',paths:selected.length?selected:[cwd],revision:manifest.revision});if(result?.content!==undefined)try{download(result.content,'website-files.zip');}catch{setProblem(t.fm_invalid);}}
 async function save(){if(!editor)return;const bytes=new TextEncoder().encode(editor.value);if(bytes.length>maxText){setProblem(t.fm_text_invalid);return;}const result=await run({action:'replace',path:editor.path,revision:editor.revision,content:encode(bytes)});if(result)setEditor(null);}
 const matches=(p:string)=>filter? p.toLowerCase().includes(filter.toLowerCase()):parent(p)===cwd;
 const rows=[...manifest.directories.filter(matches).sort().map(path=>({path,folder:true,size:0})),...manifest.files.filter(f=>matches(f.path)).sort((a,b)=>a.path.localeCompare(b.path)).map(f=>({...f,folder:false}))];
 const allSelected=rows.length>0&&rows.length<=maxBatch&&rows.every(r=>selected.includes(r.path));
 const protectedSelected=selected.some(p=>p==='index.html');
 const label=dialog?.kind==='rename'?t.fm_rename:dialog?.kind==='mkdir'?t.fm_mkdir:dialog?.kind==='create'?t.fm_create:dialog?.kind==='copy'?t.fm_copy:dialog?.kind==='move'?t.fm_move:dialog?.kind==='delete'?t.fm_delete:dialog?.kind==='extract'?t.fm_extract:t.fm_upload;
 return <div className="space-y-4">
 <div className="flex flex-wrap gap-2 border-b border-border pb-4">
 <button className={secondaryClass} disabled={blocked} onClick={()=>open('mkdir')}><FolderPlus size={16} className="me-1 inline"/>{t.fm_mkdir}</button>
 <button className={secondaryClass} disabled={blocked} onClick={()=>open('create')}><FilePlus size={16} className="me-1 inline"/>{t.fm_create}</button>
 <input ref={upload} type="file" multiple className="hidden" aria-label={t.fm_upload} disabled={blocked} onChange={e=>{const f=Array.from(e.target.files??[]);e.target.value='';void prepareUpload(f);}}/>
 <button className={primaryClass} disabled={blocked} onClick={()=>upload.current?.click()}><Upload size={16} className="me-1 inline"/>{t.fm_upload}</button>
 <input ref={extract} type="file" accept=".zip,application/zip" className="hidden" aria-label={t.fm_extract} disabled={blocked} onChange={e=>{const f=Array.from(e.target.files??[]);e.target.value='';void prepareUpload(f,true);}}/>
 <button className={secondaryClass} disabled={blocked} onClick={()=>extract.current?.click()}><Archive size={16} className="me-1 inline"/>{t.fm_extract}</button>
 <button className={secondaryClass} disabled={blocked} onClick={()=>void zipDownload()}><Archive size={16} className="me-1 inline"/>{t.fm_zip_download}</button>
 </div>
 <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(12rem,15rem)_minmax(0,1fr)]">
 <aside aria-label={t.fm_folders} className="min-w-0 rounded-lg border border-border p-3"><h2 className="mb-2 text-sm font-semibold">{t.fm_folders}</h2><div className="max-h-[28rem] space-y-1 overflow-auto"><button type="button" disabled={blocked} onClick={()=>navigate('')} aria-current={!cwd?'location':undefined} className={`flex w-full items-center gap-2 rounded-md p-2 text-start text-sm ${!cwd?'bg-accent-soft text-accent':'hover:bg-bg'}`}><Home size={16}/>{t.fm_root}</button>{[...manifest.directories].sort().map(p=><button key={p} type="button" disabled={blocked} aria-current={cwd===p?'location':undefined} onClick={()=>navigate(p)} title={p} style={{paddingInlineStart:8+(p.split('/').length-1)*12}} className={`flex w-full items-center gap-2 rounded-md py-2 pe-2 text-start text-sm ${cwd===p?'bg-accent-soft text-accent':'hover:bg-bg'}`}><Folder size={16} className="shrink-0 text-accent"/><span className="truncate">{name(p)}</span></button>)}</div></aside>
 <section aria-label={t.fm_browser} className="min-w-0 space-y-3" onDragOver={e=>{if(!blocked&&e.dataTransfer.types.includes('Files')){e.preventDefault();setDrag(true);}}} onDragLeave={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node|null))setDrag(false);}} onDrop={e=>{e.preventDefault();setDrag(false);if(!blocked)void prepareUpload(Array.from(e.dataTransfer.files));}}>
 <div className="flex flex-wrap items-center gap-2"><button className={secondaryClass} disabled={blocked||!cwd} onClick={()=>navigate(parent(cwd))} aria-label={t.fm_up}><ArrowUp size={16}/></button><div role="group" aria-label={t.fm_breadcrumb} className="flex min-w-0 flex-wrap items-center gap-1 text-sm"><button className="text-accent hover:underline" disabled={blocked} onClick={()=>navigate('')}>{t.fm_root}</button>{cwd&&cwd.split('/').map((part,i)=><span key={i} className="flex min-w-0 items-center gap-1"><ChevronRight size={14} className="shrink-0 text-muted"/><button className="break-all text-start hover:underline" disabled={blocked} onClick={()=>navigate(cwd.split('/').slice(0,i+1).join('/'))}>{part}</button></span>)}</div></div>
 <Field label={t.fm_search} value={filter} onChange={v=>{setFilter(v);setSelection([]);}} disabled={blocked}/>
 <div className="flex flex-wrap items-center gap-2"><button className={secondaryClass} disabled={blocked||!selected.length} onClick={()=>open('copy')}><Copy size={16} className="me-1 inline"/>{t.fm_copy}</button><button className={secondaryClass} disabled={blocked||!selected.length||protectedSelected} onClick={()=>open('move')}><Move size={16} className="me-1 inline"/>{t.fm_move}</button><button className={secondaryClass} disabled={blocked||!single||protectedSelected} onClick={()=>open('rename')}><PenLine size={16} className="me-1 inline"/>{t.fm_rename}</button><button className={secondaryClass} disabled={blocked||chosen===undefined||chosen>maxText||!textTypes.test(single)} onClick={()=>void read(true)}><FilePenLine size={16} className="me-1 inline"/>{t.fm_edit}</button><button className={secondaryClass} disabled={blocked||chosen===undefined||chosen>maxDownload} onClick={()=>void read(false)}><Download size={16} className="me-1 inline"/>{t.fm_download}</button><button className={`${secondaryClass} text-danger`} disabled={blocked||!selected.length||protectedSelected} onClick={()=>open('delete')}><Trash2 size={16} className="me-1 inline"/>{t.fm_delete}</button></div>
 <div className={`overflow-auto rounded-lg border ${drag?'border-accent bg-accent-soft':'border-border'}`}><table className="w-full text-start text-sm"><thead className="bg-bg text-muted"><tr><th className="p-3"><button type="button" role="checkbox" aria-label={t.fm_select_all} aria-checked={allSelected?true:selected.length?'mixed':false} disabled={blocked||!rows.length||rows.length>maxBatch} onClick={()=>setSelection(allSelected?[]:rows.map(r=>r.path))} className="grid h-5 w-5 place-items-center rounded border border-border text-accent">{allSelected?<Check size={14}/>:selected.length?'−':null}</button></th><th scope="col" className="p-3 text-start">{t.fm_name}</th><th scope="col" className="p-3 text-end">{t.static_size}</th><th scope="col" className="p-3 text-start">{t.fm_type}</th></tr></thead><tbody>
 {rows.map(r=><tr key={r.path} className={`border-t border-border ${selected.includes(r.path)?'bg-accent-soft':'hover:bg-bg'}`}><td className="p-3"><button type="button" role="checkbox" aria-label={`${t.fm_select} ${r.path}`} aria-checked={selected.includes(r.path)} disabled={blocked||(!selected.includes(r.path)&&selected.length>=maxBatch)} onClick={()=>toggle(r.path)} className="grid h-5 w-5 place-items-center rounded border border-border text-accent">{selected.includes(r.path)&&<Check size={14}/>}</button></td><td className="p-3"><button type="button" disabled={blocked} onClick={()=>r.folder?navigate(r.path):setSelection([r.path])}  className="flex items-center gap-2 break-all text-start hover:underline">{r.folder?<FolderOpen size={17} className="shrink-0 text-accent"/>:<File size={17} className="shrink-0 text-muted"/>}{filter?r.path:name(r.path)}</button></td><td className="whitespace-nowrap p-3 text-end text-muted">{r.folder?'—':sizeText(r.size)}</td><td className="p-3 text-muted">{r.folder?t.fm_folder_type:name(r.path).split('.').pop()?.toUpperCase()}</td></tr>)}
 {!rows.length&&<tr><td colSpan={4} className="p-6 text-center text-muted">{t.fm_empty}</td></tr>}</tbody></table></div>
 <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted"><span>{rows.length} {t.fm_items} · {selected.length} {t.fm_selected_count}</span><span>{t.fm_drop_help}</span></div>
 </section></div>
 {editor&&<div className="space-y-2 rounded-lg border border-border p-4"><label htmlFor="static-file-editor" className="block break-all text-sm font-medium">{t.fm_editor}: {editor.path}</label><textarea id="static-file-editor" spellCheck={false} rows={18} value={editor.value} disabled={disabled||working} onChange={e=>setEditor({...editor,value:e.target.value})} className={`${fieldClass} font-mono`} /><div className="flex gap-2"><button className={primaryClass} disabled={disabled||working||editor.revision!==manifest.revision} onClick={()=>void save()}>{t.fm_save}</button><button className={secondaryClass} disabled={working} onClick={()=>setEditor(null)}>{t.ui_cancel}</button></div>{editor.revision!==manifest.revision&&<p className="text-xs text-danger">{t.fm_stale}</p>}</div>}
 {!dialog&&<Feedback error={problem}/>}
 {dialog&&<ConfirmDialog title={label} onCancel={()=>{setDialog(null);setProblem('');}} onConfirm={()=>void apply()}><div className="space-y-3"><p className="break-all">{dialog.paths.join(', ')}</p>{['mkdir','create','rename'].includes(dialog.kind)&&<Field label={t.fm_new_name} value={target} onChange={v=>{setTarget(v);setProblem('');}}/>}{['copy','move'].includes(dialog.kind)&&<Field label={t.fm_destination_folder} value={target} onChange={v=>{setTarget(v);setProblem('');}} help={t.fm_destination_help}/>}<p>{t.fm_confirm_help}</p><Feedback error={problem}/></div></ConfirmDialog>}
 </div>;
}
