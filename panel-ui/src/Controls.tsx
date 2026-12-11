import {useEffect,useId,useRef,useState,type ReactNode} from 'react';
import {Check,AlertCircle,ChevronDown} from 'lucide-react';
import t from './locales/en.json';

export const fieldClass='panel-input block w-full min-w-0 rounded-lg border border-border bg-bg px-3 py-2.5 text-sm';
export const secondaryClass='rounded-lg border border-border bg-surface px-3 py-2 text-sm hover:bg-bg disabled:opacity-50';
export const primaryClass='rounded-lg bg-accent px-4 py-2 text-sm font-medium hover:bg-accent-hover disabled:opacity-50 [color:var(--on-accent)]';
export function Feedback({error,notice,id}:{error?:string;notice?:string;id?:string}){
 return <>{error?<p id={id} role="alert" className="mt-1.5 flex items-start gap-1.5 text-xs leading-relaxed text-danger"><AlertCircle size={14} className="mt-0.5 shrink-0"/>{error}</p>:notice?<p id={id} role="status" className="mt-1.5 flex items-start gap-1.5 text-xs leading-relaxed text-success"><Check size={14} className="mt-0.5 shrink-0"/>{notice}</p>:null}</>;
}
export function Field({label,value,onChange,type='text',autoComplete,help,error,disabled=false,id:providedId}:{label:string;value:string;onChange:(value:string)=>void;type?:'text'|'password';autoComplete?:string;help?:string;error?:string;disabled?:boolean;id?:string}){
 const generated=useId(),id=providedId??generated;
 return <div className="min-w-0"><label htmlFor={id} className="mb-1.5 block text-sm font-medium">{label}</label><input id={id} className={fieldClass} type={type} autoComplete={autoComplete} value={value} onChange={e=>onChange(e.target.value)} disabled={disabled} aria-invalid={!!error} aria-describedby={error?`${id}-error`:help?`${id}-help`:undefined}/><Feedback id={`${id}-error`} error={error}/>{help&&<p id={`${id}-help`} className="mt-1.5 text-xs leading-relaxed text-muted">{help}</p>}</div>;
}
export function RolePicker({value,onChange,options,error,disabled=false,label=t.management_role}:{label?:string;value:string;onChange:(value:string)=>void;options:import('./roles').RoleOption[];error?:string;disabled?:boolean}){
 const id=useId(),root=useRef<HTMLDivElement>(null),trigger=useRef<HTMLButtonElement>(null),list=useRef<HTMLDivElement>(null);
 const [open,setOpen]=useState(false),[active,setActive]=useState(0);
 const selected=Math.max(0,options.findIndex(o=>o.value===value));
 useEffect(()=>{if(!open)return;list.current?.focus();const outside=(e:PointerEvent)=>{if(!root.current?.contains(e.target as Node))setOpen(false);};document.addEventListener('pointerdown',outside);return()=>document.removeEventListener('pointerdown',outside);},[open]);
 useEffect(()=>{if(open)document.getElementById(`${id}-option-${active}`)?.scrollIntoView({block:'nearest'});},[open,active,id]);
 useEffect(()=>{if(disabled)setOpen(false);},[disabled]);
 function choose(index:number){const option=options[index];if(option){onChange(option.value);setOpen(false);trigger.current?.focus();}}
 return <div ref={root} className="relative min-w-0" onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node|null))setOpen(false);}}><label id={`${id}-label`} className="mb-1.5 block text-sm font-medium">{label}</label><button ref={trigger} type="button" aria-labelledby={`${id}-label ${id}-value`} aria-haspopup="listbox" aria-invalid={!!error} aria-describedby={error?`${id}-error`:undefined} aria-expanded={open} aria-controls={open?`${id}-list`:undefined} disabled={disabled} className={`flex w-full items-center justify-between gap-2 rounded-lg border ${error?'border-danger':'border-border hover:border-accent'} bg-bg px-3 py-2.5 text-start text-sm disabled:opacity-50`} onClick={()=>{setActive(selected);setOpen(!open);}} onKeyDown={e=>{if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();setActive(selected);setOpen(true);}}}><span id={`${id}-value`} className="truncate">{options.find(o=>o.value===value)?.label??value}</span><ChevronDown size={16} className={`shrink-0 text-muted transition-transform ${open?'rotate-180':''}`}/></button>{open&&<div ref={list} id={`${id}-list`} role="listbox" aria-labelledby={`${id}-label`} aria-activedescendant={`${id}-option-${active}`} tabIndex={0} className="absolute z-30 mt-1 max-h-60 w-full overflow-y-auto rounded-lg border border-border bg-surface p-1 shadow-lg focus:outline-none" onKeyDown={e=>{if(e.key==='Escape'){e.preventDefault();setOpen(false);trigger.current?.focus();}else if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();setActive(i=>(i+(e.key==='ArrowDown'?1:-1)+options.length)%options.length);}else if(e.key==='Home'||e.key==='End'){e.preventDefault();setActive(e.key==='Home'?0:options.length-1);}else if(e.key==='Enter'||e.key===' '){e.preventDefault();choose(active);}else if(e.key.length===1){const i=options.findIndex(o=>o.label.toLowerCase().startsWith(e.key.toLowerCase()));if(i>=0)setActive(i);}}}>{options.map((o,i)=><div id={`${id}-option-${i}`} role="option" aria-selected={value===o.value} key={o.value} className={`flex cursor-pointer items-center justify-between gap-2 rounded-md px-3 py-2 text-sm ${active===i?'bg-bg':''} ${value===o.value?'text-accent font-medium':''}`} onPointerMove={()=>setActive(i)} onMouseDown={e=>e.preventDefault()} onClick={()=>choose(i)}><span className="break-all">{o.label}</span>{value===o.value&&<Check size={16} className="shrink-0"/>}</div>)}</div>}<Feedback error={error} id={`${id}-error`}/></div>;
}
export function Toggle({checked,onChange,label,disabled=false}:{checked:boolean;onChange:(value:boolean)=>void;label:string;disabled?:boolean}){
 return <button type="button" role="switch" aria-checked={checked} aria-label={label} disabled={disabled} onClick={()=>onChange(!checked)} className="inline-flex items-center gap-3 rounded-lg py-1 text-sm disabled:opacity-50"><span aria-hidden="true" className={`relative h-6 w-11 rounded-full transition-colors ${checked?'bg-accent':'bg-border'}`}><span className={`absolute start-0.5 top-0.5 h-5 w-5 rounded-full bg-white transition-transform ${checked?'translate-x-5 rtl:-translate-x-5':''}`}/></span>{label}</button>;
}
export function Meter({label,value}:{label:string;value:number}){
 const percent=Number.isFinite(value)?Math.max(0,Math.min(100,value)):0;
 return <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} className="mt-3 h-2 w-full overflow-hidden rounded-full bg-border"><div className="h-full rounded-full bg-accent transition-[width] motion-reduce:transition-none" style={{width:`${percent}%`}}/></div>;
}
export function ConfirmDialog({title,children,onConfirm,onCancel}:{title:string;children:ReactNode;onConfirm:()=>void;onCancel:()=>void}){
 const ref=useRef<HTMLDialogElement>(null),id=useId();
 useEffect(()=>{const dialog=ref.current;if(dialog&&!dialog.open)dialog.showModal();return()=>{if(dialog?.open)dialog.close();};},[]);
 return <dialog ref={ref} aria-labelledby={`${id}-title`} aria-describedby={`${id}-description`} onCancel={e=>{e.preventDefault();onCancel();}} className="panel-dialog w-[calc(100%-2rem)] max-w-md rounded-xl border border-border bg-surface p-5 text-ink shadow-xl"><h2 id={`${id}-title`} className="text-lg font-semibold">{title}</h2><div id={`${id}-description`} className="mt-2 text-sm leading-relaxed text-muted">{children}</div><div className="mt-5 flex flex-wrap justify-end gap-2"><button autoFocus type="button" className={secondaryClass} onClick={onCancel}>{t.ui_cancel}</button><button type="button" className={primaryClass} onClick={onConfirm}>{t.ui_confirm}</button></div></dialog>;
}
export function loginError(value:string){return /^[a-zA-Z0-9][a-zA-Z0-9._-]{2,63}$/.test(value)?'':t.ui_username_invalid;}
export function passwordError(login:string,value:string){
 if([...value].length<15)return t.ui_password_short;
 if(new TextEncoder().encode(value).length>256)return t.ui_password_long;
 if(/\p{Cc}/u.test(value)||!value.trim()||value.toLowerCase()===login.toLowerCase())return t.ui_password_invalid;
 if(['passwordpassword','administrator123','adminadminadmin','changemechangeme','123456789012345','1234567890123456','bluecloudeadmin','bluecloudepassword'].includes(value.trim().toLowerCase()))return t.ui_password_invalid;
 return '';
}
