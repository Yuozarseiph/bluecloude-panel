import {useEffect,useRef,useState} from 'react';
import {Archive,CalendarClock,CheckCircle2,Code2,Database,Folder,Globe,Info,Layers,LayoutDashboard,LoaderCircle,Mail,Menu,Moon,Network,RefreshCw,Search,Server,Settings,Shield,Sun,Users,XCircle} from 'lucide-react';
import t from './locales/en.json';
import {checkService,type ServiceState} from './api';
const features=[
 {name:t.domains,description:t.domainsDescription,icon:Globe}, {name:t.files,description:t.filesDescription,icon:Folder},
 {name:t.databases,description:t.databasesDescription,icon:Database}, {name:t.email,description:t.emailDescription,icon:Mail},
 {name:t.security,description:t.securityDescription,icon:Shield}, {name:t.software,description:t.softwareDescription,icon:Code2},
 {name:t.dns,description:t.dnsDescription,icon:Network}, {name:t.backups,description:t.backupsDescription,icon:Archive},
 {name:t.cron,description:t.cronDescription,icon:CalendarClock}, {name:t.users,description:t.usersDescription,icon:Users},
 {name:t.settings,description:t.settingsDescription,icon:Settings}
];
function ServiceCard({name,description,state}:{name:string;description:string;state:ServiceState}){
 const Icon=state.status==='ready'?CheckCircle2:state.status==='checking'?LoaderCircle:XCircle;
 return <article className="rounded-xl border border-border bg-surface p-5"><div className="flex items-center justify-between gap-3"><span className="grid h-10 w-10 place-items-center rounded-lg bg-accent-soft text-accent"><Server size={20}/></span><span className={`flex items-center gap-1.5 text-xs font-medium ${state.status==='ready'?'text-success':state.status==='checking'?'text-muted':'text-danger'}`}><Icon size={16} className={state.status==='checking'?'animate-spin':''}/>{t[state.status]}</span></div><h3 className="mt-4 font-semibold">{name}</h3><p className="mt-1 text-sm text-muted">{description}</p>{state.version&&<p className="mt-3 text-xs text-muted">{t.version} {state.version}</p>}</article>;
}
export default function App(){
 const [theme,setTheme]=useState<'light'|'dark'>(()=>{try{const stored=localStorage.getItem('panel-theme');if(stored==='light'||stored==='dark')return stored;}catch{}return matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';});
 const [search,setSearch]=useState('');const [open,setOpen]=useState(false);
 const [api,setApi]=useState<ServiceState>({status:'checking'});const [agent,setAgent]=useState<ServiceState>({status:'checking'});
 const request=useRef<AbortController|null>(null);
 function refresh(){request.current?.abort();const controller=new AbortController();request.current=controller;setApi({status:'checking'});setAgent({status:'checking'});void checkService(false,controller.signal).then(result=>{if(!controller.signal.aborted)setApi(result);});void checkService(true,controller.signal).then(result=>{if(!controller.signal.aborted)setAgent(result);});}
 useEffect(()=>{refresh();return()=>request.current?.abort();},[]);
 useEffect(()=>{document.documentElement.dataset.theme=theme;try{localStorage.setItem('panel-theme',theme);}catch{}},[theme]);
 const visible=features.filter(f=>`${f.name} ${f.description}`.toLowerCase().includes(search.trim().toLowerCase()));
 return <div className="min-h-screen md:flex">
  <aside className={`${open?'block':'hidden'} border-b border-border bg-surface p-4 md:sticky md:top-0 md:block md:h-screen md:w-64 md:shrink-0 md:overflow-y-auto md:border-b-0 md:border-e`}>
   <div className="flex items-center gap-3 px-2 py-3"><Layers className="text-accent" size={27}/><div><div className="font-semibold tracking-tight">{t.brand}</div><div className="text-xs text-muted">{t.phase}</div></div></div>
   <nav aria-label={t.workspace} className="mt-8 space-y-1"><p className="px-3 pb-2 text-xs font-semibold uppercase tracking-wide text-muted">{t.workspace}</p><a href="#main" aria-current="page" onClick={()=>setOpen(false)} className="flex items-center gap-3 rounded-lg bg-accent-soft px-3 py-2.5 text-sm font-medium text-accent"><LayoutDashboard size={18}/>{t.dashboard}</a>{features.map(({name,icon:Icon})=><button key={name} disabled className="flex w-full cursor-not-allowed items-center gap-3 rounded-lg px-3 py-2.5 text-start text-sm text-muted opacity-80" title={t.planned}><Icon size={18}/><span>{name}</span></button>)}</nav><p className="mt-8 px-3 text-xs text-muted">{t.phaseNote}</p>
  </aside>
  <div className="min-w-0 flex-1"><header className="flex flex-wrap items-center gap-3 border-b border-border bg-surface px-4 py-4 sm:px-7"><button onClick={()=>setOpen(!open)} aria-label={t.menu} aria-expanded={open} className="rounded-lg p-2 text-muted md:hidden"><Menu size={21}/></button><div className="flex min-w-0 flex-1 items-center gap-2 rounded-lg border border-border bg-bg px-3 py-2 text-muted sm:max-w-sm"><Search size={17}/><input aria-label={t.search} placeholder={t.search} value={search} onChange={e=>setSearch(e.target.value)} className="w-full min-w-0 bg-transparent text-sm text-ink placeholder:text-muted"/></div><div className="ms-auto flex items-center gap-2"><span className="hidden text-sm text-muted sm:block">{t.language}</span><button aria-label={theme==='light'?t.dark:t.light} title={theme==='light'?t.dark:t.light} onClick={()=>setTheme(theme==='light'?'dark':'light')} className="rounded-lg border border-border p-2 text-muted hover:bg-bg">{theme==='light'?<Moon size={18}/>:<Sun size={18}/>}</button></div></header>
   <main id="main" className="mx-auto max-w-6xl px-4 py-8 sm:px-8 sm:py-12"><div className="flex flex-wrap items-center justify-between gap-4"><div><p className="text-xs font-medium text-muted">{t.preview}</p><h1 className="mt-2 text-3xl font-semibold tracking-tight">{t.overview}</h1><p className="mt-2 text-sm text-muted">{t.subtitle}</p></div><button onClick={refresh} disabled={api.status==='checking'||agent.status==='checking'} className="flex items-center gap-2 rounded-lg bg-accent px-4 py-2.5 text-sm font-medium hover:bg-accent-hover disabled:opacity-60 [color:var(--on-accent)]"><RefreshCw size={16}/>{t.refresh}</button></div>
   <div className="mt-7 flex items-start gap-3 rounded-xl border border-border bg-surface p-4 text-sm text-muted"><Info size={19} className="shrink-0 text-accent"/><p>{t.notice}</p></div>
   <section aria-live="polite" className="mt-8"><h2 className="mb-4 text-lg font-semibold">{t.serviceStatus}</h2><div className="grid gap-4 sm:grid-cols-2"><ServiceCard name={t.api} description={t.apiDescription} state={api}/><ServiceCard name={t.agent} description={t.agentDescription} state={agent}/></div></section>
   <section className="mt-10"><h2 className="mb-4 text-lg font-semibold">{t.features}</h2><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{visible.map(({name,description,icon:Icon})=><article key={name} className="rounded-xl border border-border bg-surface p-4"><div className="flex items-center justify-between gap-2"><Icon size={21} className="text-muted"/><span className="rounded-md bg-bg px-2 py-1 text-xs text-muted">{t.planned}</span></div><h3 className="mt-3 text-sm font-semibold">{name}</h3><p className="mt-1 text-xs leading-relaxed text-muted">{description}</p></article>)}</div>{visible.length===0&&<p className="rounded-xl border border-border p-6 text-sm text-muted">{t.noMatches}</p>}</section></main>
  </div></div>;
}
