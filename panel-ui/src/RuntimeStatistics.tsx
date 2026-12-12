import {useEffect,useState} from 'react';
import {Feedback,Meter,secondaryClass} from './Controls';
import t from './locales/en.json';
type IO={read_bytes_per_second:number;write_bytes_per_second:number;read_ops_per_second:number;write_ops_per_second:number;sample_ms:number};
type Metrics={cpu_percent:number;cpu_limit_percent:number|null;memory_bytes:number;memory_limit_bytes:number|null;tasks:number;task_limit:number|null;cpu_throttled_periods:number;memory_oom_kills:number;task_limit_hits:number;sample_ms:number;io?:IO};
type Site={domain:string;user_id:number;state:'static'|'unavailable'|'active'|'shared';metrics?:Metrics};
type Caps={cpu_percent:number|null;memory_bytes:number|null;tasks:number|null};
type LimitStatus={state:'matched'|'idle'|'mismatch'|'membership_unverified'|'transitioning'|'unavailable';desired:Caps;kernel?:Caps};
type AccountSlice={user_id:number;state:'active'|'inactive';metrics?:Metrics;limits?:LimitStatus};
type Snapshot={scope:string;sampled_at:string;sites:Site[];accounts?:AccountSlice[]};
const mib=(n:number)=>`${(n/1048576).toFixed(2)} MiB`;
const cpu=(n:number)=>`${n.toFixed(2)}%`;
const count=(n:number)=>String(n);
function IOUsage({io}:{io?:IO}){
 return <p className="mt-2 text-xs text-muted break-words">{io?`${t.runtime_io}: ${mib(io.read_bytes_per_second+io.write_bytes_per_second)}/s · ${t.runtime_iops}: ${(io.read_ops_per_second+io.write_ops_per_second).toFixed(2)} · ${t.runtime_window}: ${io.sample_ms} ms`:t.runtime_io_unavailable}</p>;
}
function Usage({label,used,limit,format}:{label:string;used:number;limit:number|null;format:(n:number)=>string}){
 const pct=limit!==null&&limit>0?used/limit*100:null;
 return <div className="min-w-0"><p className="text-sm font-medium">{label}</p><p className="mt-1 break-words text-sm text-muted tabular-nums">{format(used)} / {limit===null?t.runtime_unlimited:format(limit)}{pct!==null&&` (${pct.toFixed(2)}%)`}</p>{pct!==null&&<Meter label={label} value={pct}/>}</div>;
}
function sumLimit(values:(number|null)[]){return values.some(v=>v===null)?null:values.reduce<number>((s,v)=>s+(v??0),0);}
function LimitReadback({limits}:{limits:LimitStatus}){
 const format=(v:number|null,fn:(n:number)=>string)=>v===null?t.runtime_unlimited:fn(v);
 const capText=(v:Caps)=>`${format(v.cpu_percent,cpu)} / ${format(v.memory_bytes,mib)} / ${format(v.tasks,count)}`;
 return <div className="mt-3 rounded-md border border-border p-3 text-sm"><p className="font-medium">{t.runtime_limit_readback}</p><p className="mt-1 text-muted break-words">{t.runtime_limit_desired}: {capText(limits.desired)}</p><p className="mt-1 text-muted break-words">{t.runtime_limit_kernel}: {limits.kernel?capText(limits.kernel):t.runtime_limit_unavailable}</p><p role="status" className="mt-2 text-sm text-muted">{t[`runtime_limit_state_${limits.state}`]}</p></div>;
}
function Group({title,sites,slice}:{title:string;sites:Site[];slice?:AccountSlice}){
 const runtime=sites.filter(s=>s.state!=='static'),active=runtime.filter(s=>s.state==='active'&&s.metrics).map(s=>s.metrics!);
 const shared=runtime.filter(s=>s.state==='shared').length;
 const complete=runtime.length>0&&active.length===runtime.length;
 const sum=(key:'cpu_percent'|'memory_bytes'|'tasks')=>active.reduce((a,m)=>a+m[key],0);
 const sliceMetrics=slice?.state==='active'?slice.metrics:undefined;
 return <div className="mt-4 rounded-lg border border-border p-4"><h3 className="font-medium break-words">{title}</h3><p className="mt-1 text-xs text-muted">{active.length} / {runtime.length} {t.runtime_sampled}{shared>0&&` · ${shared} ${t.runtime_shared_sites}`}</p>{slice?.limits&&<LimitReadback limits={slice.limits}/>}
 {sliceMetrics?<><p className="mt-3 text-xs font-medium text-accent">{t.runtime_account_slice}</p><div className="mt-3 grid gap-4 sm:grid-cols-3"><Usage label={t.runtime_cpu} used={sliceMetrics.cpu_percent} limit={sliceMetrics.cpu_limit_percent} format={cpu}/><Usage label={t.runtime_memory} used={sliceMetrics.memory_bytes} limit={sliceMetrics.memory_limit_bytes} format={mib}/><Usage label={t.runtime_tasks} used={sliceMetrics.tasks} limit={sliceMetrics.task_limit} format={count}/></div><p className="mt-3 text-xs text-muted break-words">{t.runtime_throttled}: {sliceMetrics.cpu_throttled_periods} · {t.runtime_oom}: {sliceMetrics.memory_oom_kills} · {t.runtime_task_hits}: {sliceMetrics.task_limit_hits} · {t.runtime_window}: {sliceMetrics.sample_ms} ms</p><IOUsage io={sliceMetrics.io}/></>:complete?<><p className="mt-3 text-xs text-muted">{t.runtime_sum_scope}</p><div className="mt-3 grid gap-4 sm:grid-cols-3"><Usage label={t.runtime_cpu} used={sum('cpu_percent')} limit={sumLimit(active.map(m=>m.cpu_limit_percent))} format={cpu}/><Usage label={t.runtime_memory} used={sum('memory_bytes')} limit={sumLimit(active.map(m=>m.memory_limit_bytes))} format={mib}/><Usage label={t.runtime_tasks} used={sum('tasks')} limit={sumLimit(active.map(m=>m.task_limit))} format={count}/></div></>:<p className="mt-3 text-sm text-muted">{runtime.length?t.runtime_partial:t.runtime_no_php}</p>}
 <div className="mt-4 space-y-3">{runtime.map(s=><div key={s.domain} className="rounded-md border border-border p-3"><h4 className="text-sm font-medium break-all">{s.domain}</h4>{s.state==='active'&&s.metrics?<><div className="mt-3 grid gap-3 sm:grid-cols-3"><Usage label={t.runtime_cpu} used={s.metrics.cpu_percent} limit={s.metrics.cpu_limit_percent} format={cpu}/><Usage label={t.runtime_memory} used={s.metrics.memory_bytes} limit={s.metrics.memory_limit_bytes} format={mib}/><Usage label={t.runtime_tasks} used={s.metrics.tasks} limit={s.metrics.task_limit} format={count}/></div><p className="mt-3 text-xs text-muted break-words">{t.runtime_throttled}: {s.metrics.cpu_throttled_periods} · {t.runtime_oom}: {s.metrics.memory_oom_kills} · {t.runtime_task_hits}: {s.metrics.task_limit_hits} · {t.runtime_window}: {s.metrics.sample_ms} ms</p><IOUsage io={s.metrics.io}/></>:<p className="mt-2 text-sm text-muted">{s.state==='shared'?t.runtime_shared_site:t.runtime_unavailable}</p>}</div>)}</div></div>;
}
export function RuntimeStatisticsPanel({admin,accounts,revision}:{admin:boolean;accounts:{user_id:number;login:string}[];revision:number}){
 const [snapshot,setSnapshot]=useState<Snapshot|null>(null),[loading,setLoading]=useState(true),[error,setError]=useState(''),[refresh,setRefresh]=useState(0);
 useEffect(()=>{const c=new AbortController();setSnapshot(null);setLoading(true);setError('');fetch(admin?'/api/v1/admin/hosting/statistics':'/api/v1/account/statistics',{credentials:'same-origin',cache:'no-store',signal:c.signal}).then(async r=>{if(!r.ok)throw Error();const v=await r.json() as Snapshot;if(v.scope!=='php_preview_per_site'||!Array.isArray(v.sites))throw Error();return v;}).then(v=>{if(!c.signal.aborted)setSnapshot(v);}).catch(()=>{if(!c.signal.aborted)setError(t.runtime_load_error);}).finally(()=>{if(!c.signal.aborted)setLoading(false);});return()=>c.abort();},[admin,revision,refresh]);
 const groups=new Map<number,Site[]>();for(const a of accounts)groups.set(a.user_id,[]);for(const site of snapshot?.sites??[]){groups.set(site.user_id,[...(groups.get(site.user_id)??[]),site]);}
 return <section className="mt-6 rounded-xl border border-border bg-surface p-5"><div className="flex flex-wrap items-start justify-between gap-3"><div className="min-w-0"><h2 className="font-semibold">{t.runtime_title}</h2><p className="mt-1 text-sm text-muted">{t.runtime_scope}</p></div><button type="button" className={secondaryClass} disabled={loading} onClick={()=>setRefresh(n=>n+1)}>{t.sites_refresh}</button></div><Feedback error={error}/>{loading&&<p role="status" className="mt-3 text-sm text-muted">{t.sites_loading}</p>}{snapshot&&<><p className="mt-3 text-xs text-muted">{t.runtime_sample_time}: {new Date(snapshot.sampled_at).toLocaleString()}</p>{groups.size===0&&<p className="mt-4 text-sm text-muted">{t.runtime_no_php}</p>}{[...groups.entries()].map(([id,sites])=><Group key={id} title={id===0?t.hosting_unassigned:accounts.find(a=>a.user_id===id)?.login??t.runtime_account} sites={sites} slice={snapshot.accounts?.find(a=>a.user_id===id)}/>)}</>}</section>;
}
