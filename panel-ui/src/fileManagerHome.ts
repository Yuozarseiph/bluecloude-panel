// A navigation view of the existing server-authorized hosting inventory.
// This is not a Linux filesystem path resolver. Never send these labels to a worker.
export type HomeSite = {domain:string;document_root:string;php_preview:boolean};
export type HomeFolder = {id:string;name:string;sites:HomeSite[]};
export type HomeIdentity = {user_id:number;login:string;role:string};
export type HomeInventory = {
  sites: HomeSite[];
  owners: {domain:string;user_id:number;login:string}[];
  accounts: {user_id:number;login:string;enabled:boolean}[];
};
const validDomain=(d:unknown):d is string=>typeof d==='string'&&d.length<=253&&d.endsWith('.test')&&d.split('.').every(p=>/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(p));
const validID=(n:unknown):n is number=>typeof n==='number'&&Number.isSafeInteger(n)&&n>0;
const validLogin=(s:unknown):s is string=>typeof s==='string'&&/^[a-zA-Z0-9][a-zA-Z0-9._-]{2,63}$/.test(s);
export function inventoryEndpoint(session:HomeIdentity){
  return session.role==='admin'?'/api/v1/admin/hosting':'/api/v1/account/sites';
}
export function buildHomeFolders(data:HomeInventory, session:HomeIdentity):HomeFolder[]{
  if(!data||!Array.isArray(data.sites)||!Array.isArray(data.owners)||!Array.isArray(data.accounts))throw Error('Invalid hosting inventory');
  const admin=session.role==='admin';
  const accounts=new Map<number,HomeFolder>();
  for(const a of data.accounts){
    if(!a||!validID(a.user_id)||!validLogin(a.login)||typeof a.enabled!=='boolean'||accounts.has(a.user_id))throw Error('Invalid hosting account');
    if(admin||(a.user_id===session.user_id&&a.enabled))accounts.set(a.user_id,{id:String(a.user_id),name:a.login,sites:[]});
  }
  const own=accounts.get(session.user_id);
  const personal:HomeFolder=own??{id:String(session.user_id),name:session.login,sites:[]};
  const pool:HomeFolder={id:'unassigned',name:'Administrator websites',sites:[]};
  const ownerMap=new Map<string,number>();
  for(const o of data.owners){
    if(!o||!validDomain(o.domain)||!validID(o.user_id)||ownerMap.has(o.domain))throw Error('Invalid site owner');
    ownerMap.set(o.domain,o.user_id);
  }
  const seen=new Set<string>();
  for(const site of data.sites){
    if(!site||!validDomain(site.domain)||typeof site.document_root!=='string'||typeof site.php_preview!=='boolean'||seen.has(site.domain))throw Error('Invalid site inventory');
    seen.add(site.domain);
    const owner=ownerMap.get(site.domain);
    if(admin){
      if(owner===undefined)pool.sites.push(site);
      else {
        const folder=accounts.get(owner);
        if(!folder)throw Error('Owner missing from hosting inventory');
        folder.sites.push(site);
      }
    }else if(own&&owner===session.user_id){
      // Do not trust a global domains permission or a site row alone.
      personal.sites.push(site);
    }
  }
  const result=admin?[pool,...[...accounts.values()].sort((a,b)=>a.name.localeCompare(b.name))]:[personal];
  for(const folder of result)folder.sites.sort((a,b)=>a.domain.localeCompare(b.domain));
  return result;
}
