export type LoginFilter = 'all' | 'enabled' | 'disabled';
export const accountPageSize = 10;

type InventoryAccount = {user_id:number; login:string; enabled:boolean; package_name:string};

// The API already returns the complete authorized, bounded inventory. Filter
// before slicing so a match on a later page is never hidden by pagination.
export function accountInventoryPage<T extends InventoryAccount>(accounts:readonly T[], query:string, filter:LoginFilter, requestedPage:number){
 const needle=query.trim().toLowerCase();
 const filtered=accounts.filter(a=>(filter==='all'||a.enabled===(filter==='enabled'))&&(!needle||a.login.toLowerCase().includes(needle)||a.package_name.toLowerCase().includes(needle)||String(a.user_id)===needle));
 const total=filtered.length, pages=Math.max(1,Math.ceil(total/accountPageSize));
 const page=Math.min(pages,Math.max(1,Number.isSafeInteger(requestedPage)?requestedPage:1));
 const offset=(page-1)*accountPageSize;
 return {items:filtered.slice(offset,offset+accountPageSize),total,pages,page,first:total?offset+1:0,last:Math.min(offset+accountPageSize,total)};
}
