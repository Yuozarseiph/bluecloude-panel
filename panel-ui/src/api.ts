export type ServiceState = {status:'checking'|'ready'|'unavailable';version?:string};
export function parseStatus(value:unknown, agent=false):ServiceState {
 if(typeof value!=='object'||value===null||!('status' in value)||value.status!=='ok') return {status:'unavailable'};
 if(!agent)return {status:'ready'};
 if(!('agent_version' in value)||typeof value.agent_version!=='string'||!/^[0-9]+\.[0-9]+\.[0-9]+$/.test(value.agent_version))return {status:'unavailable'};
 return {status:'ready',version:value.agent_version};
}
export async function checkService(agent=false,signal?:AbortSignal):Promise<ServiceState>{
 try{
  const response=await fetch(agent?'/api/v1/agent/ping':'/api/v1/health',{headers:{Accept:'application/json'},cache:'no-store',signal:signal?AbortSignal.any([signal,AbortSignal.timeout(6000)]):AbortSignal.timeout(6000)});
  return response.ok?parseStatus(await response.json(),agent):{status:'unavailable'};
 }catch{return {status:'unavailable'};}
}
