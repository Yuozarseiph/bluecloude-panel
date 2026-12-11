import {useEffect,useState} from 'react';
import {ArrowUp,ChevronRight,Folder,FolderOpen,Home,RefreshCw} from 'lucide-react';
import {AccountFileManager} from './AccountFileManager';
import {StaticPublisher} from './StaticPublisher';
import {Feedback,fieldClass,secondaryClass} from './Controls';
import {buildHomeFolders,inventoryEndpoint,type HomeFolder,type HomeInventory} from './fileManagerHome';
import type {Identity} from './identity';
import t from './locales/en.json';

// Remount on account/role changes so a stale administrator view is never reused.
export function FileManagerPage({session}:{session:Identity}){
  return <AccountFiles key={`${session.user_id}:${session.role}`} session={session}/>;
}
function AccountFiles({session}:{session:Identity}){
  const admin=session.role==='admin';
  const [folders,setFolders]=useState<HomeFolder[]|null>(null);
  const [account,setAccount]=useState(admin?'':String(session.user_id));
  const [domain,setDomain]=useState(''),[filter,setFilter]=useState('');
  const [error,setError]=useState(''),[loading,setLoading]=useState(true),[refresh,setRefresh]=useState(0);
  useEffect(()=>{
    const c=new AbortController();setLoading(true);setError('');setFolders(null);
    fetch(inventoryEndpoint(session),{cache:'no-store',credentials:'same-origin',signal:c.signal})
      .then(async r=>{if(!r.ok)throw Error();return await r.json() as HomeInventory;})
      .then(v=>{const next=buildHomeFolders(v,session);if(!c.signal.aborted){setFolders(next);setAccount(id=>next.some(x=>x.id===id)?id:admin?'':String(session.user_id));}})
      .catch(()=>{if(!c.signal.aborted){setFolders(null);setError(t.sites_error);}})
      .finally(()=>{if(!c.signal.aborted)setLoading(false);});
    return()=>c.abort();
  },[refresh,admin,session.user_id,session.login,session.role]);
  const selected=folders?.find(f=>f.id===account);
  const site=selected?.sites.find(s=>s.domain===domain);
  const numericAccountId=selected&&/^\d+$/.test(selected.id)?Number(selected.id):0;
  function goAccount(id:string){setAccount(id);setDomain('');setFilter('');}
  function goHome(){goAccount(admin?'':String(session.user_id));}
  function reload(){setDomain('');setFilter('');setFolders(null);setLoading(true);setRefresh(n=>n+1);}
  return <div className="min-w-0 space-y-5">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h1 className="flex items-center gap-3 text-3xl font-semibold tracking-tight"><FolderOpen className="text-accent" size={27}/>{t.fm_title}</h1>
      {!site&&!numericAccountId&&<button className={secondaryClass} disabled={loading} onClick={reload}><RefreshCw size={16} className="me-2 inline"/>{t.fm_refresh_websites}</button>}
    </div>
    <Feedback error={error}/>
    {loading&&<p role="status" className="text-sm text-muted">{t.sites_loading}</p>}
    {!loading&&!admin&&<AccountFileManager session={session} accountId={session.user_id} accountLabel={session.login}/>}
    {!loading&&admin&&folders&&numericAccountId>0&&selected&&<AccountFileManager session={session} accountId={numericAccountId} accountLabel={selected.name} onBack={goHome}/>}
    {!loading&&admin&&folders&&site&&selected&&selected.id==='unassigned'&&<StaticPublisher key={`${selected.id}:${site.domain}`} session={session} domain={site.domain} homeLabel={selected.name} onBack={()=>setDomain('')} onRefreshHome={reload}/>}
    {!loading&&admin&&folders&&!site&&numericAccountId===0&&<section aria-label="Account home" className="min-w-0 overflow-hidden rounded-xl border border-border bg-surface">
      <div className="flex flex-wrap items-center gap-3 border-b border-border p-3 sm:p-4">
        {selected&&<button className={secondaryClass} onClick={goHome} aria-label="Parent account folder"><ArrowUp size={16}/></button>}
        <div aria-label="Home location" className="flex min-w-0 flex-1 items-center gap-2 text-sm font-medium">
          <Home size={17} className="shrink-0 text-accent"/>
          {selected?<button className="text-accent hover:underline" onClick={goHome}>Accounts</button>:<span>Accounts</span>}
          {selected&&<><ChevronRight size={14} className="shrink-0 text-muted"/><span className="break-all">{selected.name}</span></>}
        </div>
        <input aria-label="Search folders" placeholder="Search folders" className={`${fieldClass} !w-auto max-w-full`} value={filter} onChange={e=>setFilter(e.target.value)}/>
      </div>
      <div className="overflow-x-auto"><table className="w-full text-start text-sm"><thead className="bg-bg text-muted"><tr><th scope="col" className="p-3 text-start">{t.fm_name}</th><th scope="col" className="p-3 text-start">{t.fm_type}</th><th scope="col" className="p-3 text-end">{selected?'Runtime':'Websites'}</th></tr></thead><tbody>
      {!selected&&folders.filter(f=>f.name.toLowerCase().includes(filter.toLowerCase())).map(f=><tr key={f.id} className="border-t border-border hover:bg-bg"><td className="p-3"><button className="flex items-center gap-2 text-start font-medium hover:underline" onClick={()=>goAccount(f.id)}><Folder size={19} className="shrink-0 text-accent"/><span className="break-all">{f.name}</span></button></td><td className="p-3 text-muted">{f.id==='unassigned'?'Administrator static pool':'Account home'}</td><td className="p-3 text-end">{f.sites.length}</td></tr>)}
      {selected&&selected.sites.filter(s=>s.domain.includes(filter.toLowerCase())).map(s=><tr key={s.domain} className="border-t border-border hover:bg-bg"><td className="p-3"><button className="flex items-center gap-2 text-start font-medium hover:underline" onClick={()=>{setDomain(s.domain);setFilter('');}}><Folder size={19} className="shrink-0 text-accent"/><span className="break-all">{s.domain}</span></button></td><td className="p-3 text-muted">Website folder</td><td className="p-3 text-end text-muted">{s.php_preview?'PHP preview':'Static'}</td></tr>)}
      {selected&&selected.sites.length===0&&<tr><td colSpan={3} className="p-6 text-center text-muted">{t.sites_empty}</td></tr>}
      {filter&&(!selected||selected.sites.length>0)&&!(selected?selected.sites.some(s=>s.domain.includes(filter.toLowerCase())):folders.some(f=>f.name.toLowerCase().includes(filter.toLowerCase())))&&<tr><td colSpan={3} className="p-6 text-center text-muted">{t.fm_empty}</td></tr>}
      </tbody></table></div>
      <p className="border-t border-border px-4 py-3 text-xs text-muted">{selected?`${selected.sites.length} websites`:`${folders.length} accounts`} · Select an account to open its Linux Home</p>
    </section>}
  </div>;
}
