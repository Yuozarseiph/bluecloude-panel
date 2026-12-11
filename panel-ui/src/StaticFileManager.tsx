import {useRef,useState} from 'react';
import {Folder,File,Download,FilePenLine,Upload,FolderPlus,FilePlus,Copy,Move,Trash2} from 'lucide-react';
import {Field,Feedback,ConfirmDialog,fieldClass,primaryClass,secondaryClass} from './Controls';
import t from './locales/en.json';

export type StaticManifest={status:string;files:{path:string;size:number}[];directories:string[];revision:string;total_bytes:number;backup_available:boolean;content?:string};
type Command={action:'read'|'mkdir'|'create'|'replace'|'delete'|'move'|'copy';path:string;revision:string;content?:string;destination?:string};
const maxFile=1024*1024;
const maxText=256*1024;
const textTypes=/\.(html|css|js|txt|svg)$/;
const fileTypes=/\.(html|css|js|png|jpg|jpeg|gif|webp|ico|svg|woff|woff2|txt)$/;
function validPath(value:string,directory=false){const pieces=value.split('/');return value.length<=240&&pieces.length<=8&&pieces.every(p=>/^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/.test(p))&&(directory||fileTypes.test(value));}
export function sizeText(n:number){return n<1024?`${n} B`:n<1048576?`${(n/1024).toFixed(1)} KiB`:`${(n/1048576).toFixed(2)} MiB`;}
function encode(bytes:Uint8Array){let out='';for(let i=0;i<bytes.length;i+=8192)out+=String.fromCharCode(...bytes.subarray(i,i+8192));return btoa(out);}
function decode(content:string){return Uint8Array.from(atob(content),c=>c.charCodeAt(0));}
export function StaticFileManager({manifest,disabled,request}:{manifest:StaticManifest;disabled:boolean;request:(command:Command)=>Promise<StaticManifest|null>}){
 const [selection,setSelection]=useState(''),[path,setPath]=useState(''),[problem,setProblem]=useState(''),[filter,setFilter]=useState(''),[editor,setEditor]=useState<{path:string;revision:string;value:string}|null>(null),[confirm,setConfirm]=useState<Command|null>(null),[working,setWorking]=useState(false);
 const upload=useRef<HTMLInputElement>(null);
 const chosen=manifest.files.find(f=>f.path===selection),dir=manifest.directories.includes(selection),exists=!!chosen||dir;
 const blocked=disabled||working||!!confirm;
 const command=(action:Command['action'],target:string,extra:Partial<Command>={}):Command=>({action,path:target,revision:manifest.revision,...extra});
 async function run(cmd:Command){setProblem('');setWorking(true);try{return await request(cmd);}finally{setWorking(false);}}
 function target(action:'mkdir'|'create'|'move'|'copy'){
  if(!validPath(path,action==='mkdir'||((action==='move'||action==='copy')&&dir))){setProblem(t.fm_path_required);return;}
  if(action==='move'||action==='copy'){if(!exists)return;setConfirm(command(action,selection,{destination:path}));}
  else setConfirm(command(action,path,action==='create'?{content:''}:{}));
 }
 async function read(edit:boolean){if(!chosen)return;const result=await run(command('read',selection));if(result?.content===undefined)return;
  try{const bytes=decode(result.content);if(edit){if(bytes.length>maxText||bytes.includes(0))throw Error();setEditor({path:selection,revision:result.revision,value:new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes)});}
  else{const url=URL.createObjectURL(new Blob([bytes],{type:'application/octet-stream'}));const a=document.createElement('a');a.href=url;a.download=selection.split('/').pop()||'download';document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}}
  catch{setProblem(t.fm_text_invalid);}
 }
 async function prepareUpload(file:File){setProblem('');if(!validPath(path)){setProblem(t.fm_path_required);return;}if(file.size>maxFile){setProblem(t.fm_file_limit);return;}
  setWorking(true);try{const present=manifest.files.some(f=>f.path===path);setConfirm(command(present?'replace':'create',path,{content:encode(new Uint8Array(await file.arrayBuffer()))}));}catch{setProblem(t.fm_file_limit);}finally{setWorking(false);}
 }
 function save(){if(!editor)return;const bytes=new TextEncoder().encode(editor.value);if(bytes.length>maxText){setProblem(t.fm_text_invalid);return;}setConfirm({action:'replace',path:editor.path,revision:editor.revision,content:encode(bytes)});}
 async function apply(){const cmd=confirm;if(!cmd)return;setConfirm(null);const result=await run(cmd);if(result){setEditor(null);setSelection(cmd.destination??(cmd.action==='delete'?'':cmd.path));setPath('');}}
 const matches=(p:string)=>p.toLowerCase().includes(filter.toLowerCase());
 return <div className="space-y-4 border-t border-border pt-4"><h3 className="font-semibold">{t.fm_title}</h3><p className="text-xs text-muted">{t.fm_scope}</p>
 <div className="grid gap-3 md:grid-cols-2"><Field label={t.fm_search} value={filter} onChange={setFilter} disabled={blocked}/><Field label={t.fm_target} value={path} onChange={v=>{setPath(v);setProblem('');}} help={t.fm_target_help} error={problem===t.fm_path_required?problem:undefined} disabled={blocked}/></div>
 <div className="flex flex-wrap gap-2"><button className={secondaryClass} disabled={blocked} onClick={()=>target('mkdir')}><FolderPlus size={16} className="me-1 inline"/>{t.fm_mkdir}</button><button className={secondaryClass} disabled={blocked} onClick={()=>target('create')}><FilePlus size={16} className="me-1 inline"/>{t.fm_create}</button><input ref={upload} type="file" className="hidden" aria-label={t.fm_upload} disabled={blocked} onChange={e=>{const f=e.target.files?.[0];e.target.value='';if(f)void prepareUpload(f);}}/><button className={secondaryClass} disabled={blocked} onClick={()=>path.trim()?upload.current?.click():setProblem(t.fm_path_required)}><Upload size={16} className="me-1 inline"/>{t.fm_upload}</button><button className={secondaryClass} disabled={blocked||!exists} onClick={()=>target('copy')}><Copy size={16} className="me-1 inline"/>{t.fm_copy}</button><button className={secondaryClass} disabled={blocked||!exists||selection==='index.html'} onClick={()=>target('move')}><Move size={16} className="me-1 inline"/>{t.fm_move}</button><button className={secondaryClass} disabled={blocked||!exists||selection==='index.html'} onClick={()=>setConfirm(command('delete',selection))}><Trash2 size={16} className="me-1 inline"/>{t.fm_delete}</button></div>
 <p className="text-xs text-muted">{t.fm_selected}: <span className="break-all font-medium text-ink">{exists?selection:t.fm_none}</span></p>
 <div className="flex flex-wrap gap-2"><button className={secondaryClass} disabled={blocked||!chosen||chosen.size>maxFile} onClick={()=>void read(false)}><Download size={16} className="me-1 inline"/>{t.fm_download}</button><button className={secondaryClass} disabled={blocked||!chosen||chosen.size>maxText||!textTypes.test(selection)} onClick={()=>void read(true)}><FilePenLine size={16} className="me-1 inline"/>{t.fm_edit}</button></div>
 <div className="max-h-96 overflow-auto rounded-lg border border-border"><table className="w-full text-start text-sm"><thead className="bg-surface text-muted"><tr><th scope="col" className="p-2 text-start">{t.static_path}</th><th scope="col" className="p-2 text-end">{t.static_size}</th></tr></thead><tbody>
 {manifest.directories.filter(matches).map(d=><tr key={d} className={`border-t border-border ${selection===d?'bg-bg':''}`}><td className="p-2"><button type="button" aria-pressed={selection===d} disabled={blocked} onClick={()=>setSelection(d)} className="flex items-center gap-2 break-all text-start"><Folder size={16} aria-hidden="true" className="shrink-0 text-accent"/>{d}/</button></td><td className="p-2 text-end text-muted">—</td></tr>)}
 {manifest.files.filter(f=>matches(f.path)).map(f=><tr key={f.path} className={`border-t border-border ${selection===f.path?'bg-bg':''}`}><td className="p-2"><button type="button" aria-pressed={selection===f.path} disabled={blocked} onClick={()=>setSelection(f.path)} className="flex items-center gap-2 break-all text-start"><File size={16} aria-hidden="true" className="shrink-0 text-muted"/>{f.path}</button></td><td className="whitespace-nowrap p-2 text-end text-muted">{sizeText(f.size)}</td></tr>)}
 </tbody></table></div>
 {editor&&<div className="space-y-2 rounded-lg border border-border p-3"><label htmlFor="static-file-editor" className="block break-all text-sm font-medium">{t.fm_editor}: {editor.path}</label><textarea id="static-file-editor" spellCheck={false} rows={12} value={editor.value} disabled={blocked} onChange={e=>setEditor({...editor,value:e.target.value})} className={`${fieldClass} font-mono`} /><div className="flex gap-2"><button className={primaryClass} disabled={blocked||editor.revision!==manifest.revision} onClick={save}>{t.fm_save}</button><button className={secondaryClass} disabled={blocked} onClick={()=>setEditor(null)}>{t.ui_cancel}</button></div>{editor.revision!==manifest.revision&&<p className="text-xs text-danger">{t.fm_stale}</p>}</div>}
 <Feedback error={problem===t.fm_path_required?undefined:problem}/>{confirm&&<ConfirmDialog title={t.fm_confirm} onCancel={()=>setConfirm(null)} onConfirm={()=>void apply()}>{confirm.action}: {confirm.path}{confirm.destination?` → ${confirm.destination}`:''}. {t.fm_confirm_help}</ConfirmDialog>}
 </div>;
}
