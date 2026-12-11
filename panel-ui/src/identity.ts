import type {Permissions} from './roles';
export type Identity = {user_id:number; login:string; role:string; permissions:Permissions; csrf_token:string; idle_expires_at:number; absolute_expires_at:number};
export class IdentityError extends Error {constructor(public status:number){super(`HTTP ${status}`);}}
async function call(path:string, init:RequestInit={}):Promise<unknown>{
 const response=await fetch('/api/v1/auth/'+path,{...init,credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(10000),headers:{Accept:'application/json',...init.headers}});
 if(!response.ok)throw new IdentityError(response.status);
 return response.json();
}
export async function identity():Promise<Identity|null>{
 try{
  const v=await call('session') as Partial<Identity>|null;
  if(!v||typeof v.login!=='string'||!Number.isSafeInteger(v.user_id)||!(/^(admin|user|custom:[a-z0-9][a-z0-9-]{1,30}[a-z0-9])$/.test(v.role??''))||!v.permissions||!['metrics','domains','audit'].every(k=>typeof v.permissions?.[k as keyof Permissions]==='boolean')||typeof v.csrf_token!=='string'||!/^[A-Za-z0-9_-]{43}$/.test(v.csrf_token)||!Number.isSafeInteger(v.idle_expires_at)||!Number.isSafeInteger(v.absolute_expires_at))throw new Error('Invalid session response');
  return v as Identity;
 }catch(e){if(e instanceof IdentityError&&e.status===401)return null;throw e;}
}
export async function signIn(login:string,password:string){await call('login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({login,password})});const session=await identity();if(!session)throw new IdentityError(401);return session;}
export async function signOut(session:Identity){await call('logout',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token},body:'{}'});}
