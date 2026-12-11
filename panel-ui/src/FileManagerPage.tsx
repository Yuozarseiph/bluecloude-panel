import {useEffect,useState} from 'react';
import {FolderOpen,RefreshCw} from 'lucide-react';
import {StaticPublisher} from './StaticPublisher';
import {Feedback,secondaryClass} from './Controls';
import type {Identity} from './identity';
import t from './locales/en.json';
export function FileManagerPage({session}:{session:Identity}){
 const [domains,setDomains]=useState<string[]|null>(null),[error,setError]=useState(''),[loading,setLoading]=useState(true),[refresh,setRefresh]=useState(0);
 useEffect(()=>{const c=new AbortController();setLoading(true);setError('');fetch(session.role==='admin'?'/api/v1/admin/preview-sites':'/api/v1/account/sites',{cache:'no-store',credentials:'same-origin',signal:c.signal}).then(async r=>{if(!r.ok)throw Error();return await r.json() as {sites:{domain:string}[]};}).then(v=>{if(!c.signal.aborted)setDomains(v.sites.map(s=>s.domain));}).catch(()=>{if(!c.signal.aborted){setDomains(null);setError(t.sites_error);}}).finally(()=>{if(!c.signal.aborted)setLoading(false);});return()=>c.abort();},[refresh,session.user_id,session.role]);
 return <><div className="flex flex-wrap items-center justify-between gap-3"><div><h1 className="flex items-center gap-3 text-3xl font-semibold tracking-tight"><FolderOpen className="text-accent" size={27}/>{t.fm_title}</h1><p className="mt-2 text-sm text-muted">{session.role==='admin'?t.fm_page_scope:t.fm_tenant_scope}</p></div><button className={secondaryClass} disabled={loading} onClick={()=>setRefresh(v=>v+1)}><RefreshCw size={16} className="me-2 inline"/>{t.fm_refresh_websites}</button></div>{loading&&<p role="status" className="mt-5 text-sm text-muted">{t.sites_loading}</p>}<Feedback error={error}/>{domains?.length===0&&<p className="mt-5 text-sm text-muted">{session.role==='admin'?t.sites_empty:t.fm_no_owned_sites}</p>}{domains&&domains.length>0&&<StaticPublisher session={session} domains={domains}/>}</>;
}
