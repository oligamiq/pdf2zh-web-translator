import { reserveWeeklyRequest, readWeeklyBudget, parseWeeklyLimit, type BudgetDatabase, type WeeklyFreeState } from './weeklyFreeBudget';
type ServiceTarget = { fetch(input: Request): Promise<Response> };
export type GeminiRelayEnv = {
  GEMINI_GATEWAY?: ServiceTarget;
  DB?: BudgetDatabase;
  PDFTR_FREE_WEEKLY_REQUEST_LIMIT?: string;
  PDFTR_GEMINI_PROXY_TOKEN?: string;
  GEMINI_GATEWAY_BEARER?: string;
};

const targetPath='/internal/gemini/v1/chat/completions';
const internalEndpoint='https://gemini-gateway.internal/v1/pdftr/chat/completions';
const meterPath='/internal/gemini/budget/reserve';
const statusPath='/internal/gemini/budget/status';
const usageEndpoint='https://gemini-gateway.internal/v1/usage';

function sameToken(actual: unknown, expected: string): boolean {
  if(typeof actual!=='string'||actual.length!==expected.length)return false;
  let difference=0;
  for(let i=0;i<actual.length;i++)difference|=actual.charCodeAt(i)^expected.charCodeAt(i);
  return difference===0;
}

function err(status: number, code: string): Response {
  return Response.json({error:{code,message:'Gemini translation gateway unavailable'}},{status,headers:{'Cache-Control':'no-store'}});
}

/** PC translator -> authenticated PDFTR Worker -> internal Gemini Gateway Worker (SSE passthrough). */
export async function proxyGeminiChat(request: Request,env: GeminiRelayEnv): Promise<Response> {
  if(new URL(request.url).pathname!==targetPath)return err(404,'not_found');
  if(!env.PDFTR_GEMINI_PROXY_TOKEN||!env.GEMINI_GATEWAY_BEARER||!env.GEMINI_GATEWAY)
    return err(503,'configuration_error');
  const supplied=request.headers.get('Authorization');
  if(!sameToken(supplied,'Bearer '+env.PDFTR_GEMINI_PROXY_TOKEN))return err(401,'unauthorized');
  if(request.method!=='POST')return err(405,'method_not_allowed');
  if(!request.headers.get('Content-Type')?.toLowerCase().startsWith('application/json'))return err(415,'unsupported_media_type');
  // The versioned Gateway route reserves one attempt through the authenticated callback below.
  // Never precharge here or fall back to an unmetered legacy route.
  if(!env.DB||parseWeeklyLimit(env.PDFTR_FREE_WEEKLY_REQUEST_LIMIT)===null)return err(503,'free_weekly_quota_unavailable');
  const headers=new Headers({
    Authorization:'Bearer '+env.GEMINI_GATEWAY_BEARER,
    'Content-Type':'application/json',
    Accept:request.headers.get('Accept')==='text/event-stream'?'text/event-stream':'application/json'
  });
  try {
    const outbound=new Request(internalEndpoint,{
      method:'POST',headers,body:request.body,signal:request.signal,duplex:'half'
    } as RequestInit & {duplex:'half'});
    const upstream=await env.GEMINI_GATEWAY.fetch(outbound);
    const responseHeaders=new Headers({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});
    for(const name of ['Content-Type','Retry-After']){
      const value=upstream.headers.get(name);if(value)responseHeaders.set(name,value);
    }
    return new Response(upstream.body,{status:upstream.status,headers:responseHeaders});
  } catch {
    return err(502,'gateway_unreachable');
  }
}

/** Gateway-only reservation callback: one atomic D1 reservation per admitted Google attempt. */
export async function reserveGeminiAttempt(request: Request,env: GeminiRelayEnv): Promise<Response> {
  if(new URL(request.url).pathname!==meterPath)return err(404,'not_found');
  if(!env.GEMINI_GATEWAY_BEARER)return err(503,'configuration_error');
  if(!sameToken(request.headers.get('Authorization'),'Bearer '+env.GEMINI_GATEWAY_BEARER))return err(401,'unauthorized');
  if(request.method!=='POST')return err(405,'method_not_allowed');
  if(request.signal.aborted)return err(499,'request_cancelled');
  const admission=await reserveWeeklyRequest(env.DB,env.PDFTR_FREE_WEEKLY_REQUEST_LIMIT);
  if(!admission.allowed) {
    if(admission.status===429){
      const headers=new Headers({'Cache-Control':'no-store','Retry-After':String(admission.retryAfter)});
      return Response.json({error:{code:'free_weekly_quota_exhausted',message:'Weekly shared Free translation quota exhausted'}},{status:429,headers});
    }
    return err(503,'free_weekly_quota_unavailable');
  }
  return new Response(null,{status:204,headers:{'Cache-Control':'no-store'}});
}

/** Read-only Gateway callback. No reservations, provider calls or user data. */
export async function readGeminiBudgetStatus(request: Request,env: GeminiRelayEnv): Promise<Response> {
  if(new URL(request.url).pathname!==statusPath)return err(404,'not_found');
  if(!env.GEMINI_GATEWAY_BEARER)return err(503,'configuration_error');
  if(!sameToken(request.headers.get('Authorization'),'Bearer '+env.GEMINI_GATEWAY_BEARER))return err(401,'unauthorized');
  if(request.method!=='GET')return err(405,'method_not_allowed');
  if(request.signal.aborted)return err(499,'request_cancelled');
  if(!env.DB||parseWeeklyLimit(env.PDFTR_FREE_WEEKLY_REQUEST_LIMIT)===null)return err(503,'free_weekly_quota_unavailable');
  try {
    return Response.json(await readWeeklyBudget(env.DB,env.PDFTR_FREE_WEEKLY_REQUEST_LIMIT),{headers:{'Cache-Control':'no-store'}});
  } catch { return err(503,'free_weekly_quota_unavailable'); }
}

/** Consumer-facing status uses Gateway's read-only API, never its reserve callback. */
export async function readGatewayWeeklyUsage(env: GeminiRelayEnv,signal?: AbortSignal): Promise<WeeklyFreeState> {
  if(!env.GEMINI_GATEWAY||!env.GEMINI_GATEWAY_BEARER)throw Error('gateway usage unavailable');
  const deadline=AbortSignal.timeout(10000);
  const result=await env.GEMINI_GATEWAY.fetch(new Request(usageEndpoint,{headers:{Authorization:'Bearer '+env.GEMINI_GATEWAY_BEARER},signal:signal?AbortSignal.any([signal,deadline]):deadline}));
  if(!result.ok){result.body?.cancel().catch(()=>{});throw Error('gateway usage unavailable');}
  const data=await result.json() as {client_id?:unknown;free_shared_weekly_requests?:WeeklyFreeState};
  const x=data?.free_shared_weekly_requests;
  const iso=(value:unknown):value is string=>typeof value==='string'&&Number.isFinite(Date.parse(value))&&new Date(value).toISOString()===value;
  if(data?.client_id!=='app-pdftr'||!x||!Number.isSafeInteger(x.limit)||x.limit<=0||!Number.isSafeInteger(x.used)||x.used<0||x.remaining!==Math.max(0,x.limit-x.used)||x.unit!=='gateway_requests'||x.shared!==true||!iso(x.week_start)||!iso(x.reset_at)||Date.parse(x.reset_at)-Date.parse(x.week_start)!==604800000)throw Error('invalid gateway usage');
  const {limit,used,remaining,week_start,reset_at,unit,shared}=x;
  return {limit,used,remaining,week_start,reset_at,unit,shared};
}
