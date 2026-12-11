import {useEffect,useId,useRef,type ReactNode} from 'react';
import {Check,AlertCircle} from 'lucide-react';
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
export function RolePicker({value,onChange,disabled=false}:{value:'admin'|'user';onChange:(value:'admin'|'user')=>void;disabled?:boolean}){
 return <fieldset disabled={disabled} className="min-w-0"><legend className="mb-1.5 text-sm font-medium">{t.management_role}</legend><div className="flex gap-1 rounded-lg bg-bg p-1">{(['user','admin'] as const).map(role=><button key={role} type="button" aria-pressed={value===role} className={`min-w-0 flex-1 rounded-md px-2 py-2 text-sm font-medium ${value===role?'bg-accent-soft text-accent':'text-muted hover:bg-surface'} disabled:opacity-50`} onClick={()=>onChange(role)}>{role==='user'?t.management_user:t.management_administrator}</button>)}</div></fieldset>;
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
 return <dialog ref={ref} aria-labelledby={`${id}-title`} aria-describedby={`${id}-description`} onCancel={e=>{e.preventDefault();onCancel();}} className="panel-dialog w-[calc(100%-2rem)] max-w-md rounded-xl border border-border bg-surface p-5 text-ink shadow-xl"><h2 id={`${id}-title`} className="text-lg font-semibold">{title}</h2><p id={`${id}-description`} className="mt-2 text-sm leading-relaxed text-muted">{children}</p><div className="mt-5 flex flex-wrap justify-end gap-2"><button autoFocus type="button" className={secondaryClass} onClick={onCancel}>{t.ui_cancel}</button><button type="button" className={primaryClass} onClick={onConfirm}>{t.ui_confirm}</button></div></dialog>;
}
export function loginError(value:string){return /^[a-zA-Z0-9][a-zA-Z0-9._-]{2,63}$/.test(value)?'':t.ui_username_invalid;}
export function passwordError(login:string,value:string){
 if([...value].length<15)return t.ui_password_short;
 if(new TextEncoder().encode(value).length>256)return t.ui_password_long;
 if(/\p{Cc}/u.test(value)||!value.trim()||value.toLowerCase()===login.toLowerCase())return t.ui_password_invalid;
 if(['passwordpassword','administrator123','adminadminadmin','changemechangeme','123456789012345','1234567890123456','bluecloudeadmin','bluecloudepassword'].includes(value.trim().toLowerCase()))return t.ui_password_invalid;
 return '';
}
