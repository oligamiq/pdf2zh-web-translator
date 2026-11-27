const test = require('node:test');
const assert = require('node:assert/strict');
const {proxyGeminiChat,reserveGeminiAttempt,readGeminiBudgetStatus,readGatewayWeeklyUsage} = require('../.tmp/gemini-relay-test/geminiRelay.js');

const url='https://pdftr.oligami.workers.dev/internal/gemini/v1/chat/completions';
const body=JSON.stringify({model:'gemini-3.1-flash-lite',messages:[{role:'user',content:'Translate text'}],stream:true});
const makeRequest=(token='pdftr-proxy-secret')=>new Request(url,{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json','Accept':'text/event-stream','X-Irrelevant':'do-not-forward'},body});
const weeklyDb=()=>{
 const rows=new Map();
 return {rows,prepare(sql){return {bind(...args){return {
  async run(){if(!sql.includes('ON CONFLICT'))throw Error('unexpected SQL');
   const [week,limit]=args,used=rows.get(week)||0;
   if(used>=limit)return {meta:{changes:0}};
   rows.set(week,used+1);return {meta:{changes:1}};},
  async first(){return {used:rows.get(args[0])||0};}
 };}};}};
};
const env=(overrides={})=>({
 PDFTR_GEMINI_PROXY_TOKEN:'pdftr-proxy-secret',GEMINI_GATEWAY_BEARER:'gateway-client-secret',
 PDFTR_FREE_WEEKLY_REQUEST_LIMIT:'10',DB:weeklyDb(),...overrides
});

test('requires a configured proxy secret and does not call gateway on bad authorization',async()=>{
 let called=0;const binding={fetch:async()=>{called++;return Response.json({})}};
 for(const token of ['wrong','',null]){
  const response=await proxyGeminiChat(makeRequest(token),env({GEMINI_GATEWAY:binding}));
  assert.equal(response.status,401);
 }
 const noAuth=await proxyGeminiChat(new Request(url,{method:'POST',headers:{'Content-Type':'application/json'},body}),env({GEMINI_GATEWAY:binding}));
 assert.equal(noAuth.status,401);
 const missing=await proxyGeminiChat(makeRequest(),env({PDFTR_GEMINI_PROXY_TOKEN:undefined,GEMINI_GATEWAY:binding}));
 assert.equal(missing.status,503); assert.equal(called,0);
});

test('streams the response through service binding and never forwards the proxy token',async()=>{
 let outboundRequest;
 const stream=new ReadableStream({start(c){c.enqueue(new TextEncoder().encode('data: {"choices":[{"delta":{"content":"OK"}}]}\\n\\n'));c.enqueue(new TextEncoder().encode('data: [DONE]\\n\\n'));c.close();}});
 const binding={fetch:async r=>{outboundRequest=r;return new Response(stream,{status:200,headers:{'Content-Type':'text/event-stream','Set-Cookie':'DO_NOT_FORWARD','X-Api-Key':'DO_NOT_FORWARD'}});}};
 const response=await proxyGeminiChat(makeRequest(),env({GEMINI_GATEWAY:binding}));
 assert.equal(response.status,200);assert.equal(response.headers.get('content-type'),'text/event-stream');
 assert.equal(response.headers.has('set-cookie'),false);assert.equal(response.headers.has('x-api-key'),false);
 const payload=await outboundRequest.text();assert.equal(payload,body);
 assert.equal(new URL(outboundRequest.url).pathname,'/v1/pdftr/chat/completions');
 assert.equal(outboundRequest.headers.get('Authorization'),'Bearer gateway-client-secret');
 assert.equal(outboundRequest.headers.has('X-Irrelevant'),false);
 assert.equal(await response.text(),'data: {"choices":[{"delta":{"content":"OK"}}]}\\n\\ndata: [DONE]\\n\\n');
});

test('rejects unsupported method and media type; preserves 429 retry-after without retrying',async()=>{
 let attempts=0;const binding={fetch:async()=>{attempts++;return Response.json({error:{code:'limit_reached'}},{status:429,headers:{'Retry-After':'45'}});}};
 const badType=new Request(url,{method:'POST',headers:{Authorization:'Bearer pdftr-proxy-secret','Content-Type':'text/plain'},body:'hi'});
 assert.equal((await proxyGeminiChat(badType,env({GEMINI_GATEWAY:binding}))).status,415);
 assert.equal((await proxyGeminiChat(new Request(url,{method:'GET',headers:{Authorization:'Bearer pdftr-proxy-secret'}}),env({GEMINI_GATEWAY:binding}))).status,405);
 const good=await proxyGeminiChat(makeRequest(),env({GEMINI_GATEWAY:binding}));
 assert.equal(good.status,429);assert.equal(good.headers.get('Retry-After'),'45');assert.equal(attempts,1);
});

test('does not expose upstream failure information on transport errors',async()=>{
 const r=await proxyGeminiChat(makeRequest(),env({GEMINI_GATEWAY:{fetch:async()=>{throw Error('secret leak')} }}));
 assert.equal(r.status,502);assert.doesNotMatch(await r.text(),/secret leak/);
});

const meterRequest=(token='gateway-client-secret',method='POST')=>new Request('https://pdftr.internal/internal/gemini/budget/reserve',{method,headers:{Authorization:'Bearer '+token}});
const mockMeteredGateway=(e,upstream)=>({fetch:async request=>{
 assert.equal(new URL(request.url).pathname,'/v1/pdftr/chat/completions');
 const reservation=await reserveGeminiAttempt(meterRequest(),e);
 if(reservation.status!==204)return reservation;
 return upstream();
}});

test('shared Free weekly budget rejects a second valid Gemini request after cap',async()=>{
 let calls=0;
 const e=env({PDFTR_FREE_WEEKLY_REQUEST_LIMIT:'1'});e.GEMINI_GATEWAY=mockMeteredGateway(e,async()=>{calls++;return Response.json({ok:true})});
 assert.equal((await proxyGeminiChat(makeRequest(),e)).status,200);
 const over=await proxyGeminiChat(makeRequest(),e);
 assert.equal(over.status,429);
 assert.equal(over.headers.has('Retry-After'),true);
 assert.equal(calls,1);
 assert.deepEqual([...e.DB.rows.values()],[1]);
});

test('unauthorized, wrong method/media and misconfiguration cannot consume or bypass Free quota',async()=>{
 let calls=0;
 const e=env({PDFTR_FREE_WEEKLY_REQUEST_LIMIT:'1'});e.GEMINI_GATEWAY=mockMeteredGateway(e,async()=>{calls++;return Response.json({ok:true})});
 assert.equal((await proxyGeminiChat(makeRequest('invalid'),e)).status,401);
 assert.equal((await proxyGeminiChat(new Request(url,{method:'GET',headers:{Authorization:'Bearer pdftr-proxy-secret'}}),e)).status,405);
 assert.equal((await proxyGeminiChat(new Request(url,{method:'POST',headers:{Authorization:'Bearer pdftr-proxy-secret','Content-Type':'text/plain'},body:'hi'}),e)).status,415);
 assert.equal(e.DB.rows.size,0);
 assert.equal((await proxyGeminiChat(makeRequest(),e)).status,200);
 assert.equal(calls,1);
 assert.equal((await proxyGeminiChat(makeRequest(),env({PDFTR_FREE_WEEKLY_REQUEST_LIMIT:undefined,GEMINI_GATEWAY:e.GEMINI_GATEWAY}))).status,503);
 assert.equal((await proxyGeminiChat(makeRequest(),env({DB:undefined,GEMINI_GATEWAY:e.GEMINI_GATEWAY}))).status,503);
 assert.equal(calls,1);
});

test('admitted provider errors still consume a weekly shared attempt; cannot retry past cap',async()=>{
 let calls=0;
 const e=env({PDFTR_FREE_WEEKLY_REQUEST_LIMIT:'1'});e.GEMINI_GATEWAY=mockMeteredGateway(e,async()=>{calls++;return Response.json({error:'upstream'},{status:429})});
 assert.equal((await proxyGeminiChat(makeRequest(),e)).status,429);
 const second=await proxyGeminiChat(makeRequest(),e);
 assert.equal(second.status,429);
 assert.equal(calls,1);
});


test('meter callback requires the dedicated Gateway bearer and only POST',async()=>{
 const e=env({PDFTR_FREE_WEEKLY_REQUEST_LIMIT:'1'});
 assert.equal((await reserveGeminiAttempt(meterRequest('pdftr-proxy-secret'),e)).status,401);
 assert.equal((await reserveGeminiAttempt(meterRequest('gateway-client-secret','GET'),e)).status,405);
 assert.equal(e.DB.rows.size,0);
 assert.equal((await reserveGeminiAttempt(meterRequest(),e)).status,204);
 const denied=await reserveGeminiAttempt(meterRequest(),e);assert.equal(denied.status,429);assert.ok(Number(denied.headers.get('Retry-After'))>0);
 assert.deepEqual([...e.DB.rows.values()],[1]);
 assert.equal((await reserveGeminiAttempt(meterRequest(),env({DB:undefined}))).status,503);
});

test('relay does not precharge; a gateway waiting for capacity spends no weekly quota',async()=>{
 const e=env({GEMINI_GATEWAY:{fetch:async r=>{assert.equal(new URL(r.url).pathname,'/v1/pdftr/chat/completions');return Response.json({error:{code:'limit_reached'}},{status:503});}}});
 assert.equal((await proxyGeminiChat(makeRequest(),e)).status,503);assert.equal(e.DB.rows.size,0);
});

test('old gateway version missing metered route fails closed without spending budget or legacy fallback',async()=>{
 let calls=0;const e=env({GEMINI_GATEWAY:{fetch:async r=>{calls++;assert.equal(new URL(r.url).pathname,'/v1/pdftr/chat/completions');return new Response('not found',{status:404});}}});
 assert.equal((await proxyGeminiChat(makeRequest(),e)).status,404);assert.equal(calls,1);assert.equal(e.DB.rows.size,0);
});


const statusRequest=(token='gateway-client-secret',method='GET')=>new Request('https://pdftr.internal/internal/gemini/budget/status',{method,headers:{Authorization:'Bearer '+token}});
test('weekly budget status callback is authorized, read-only, and reports missing configuration',async()=>{
 const e=env({PDFTR_FREE_WEEKLY_REQUEST_LIMIT:'2'});
 assert.equal((await readGeminiBudgetStatus(statusRequest('pdftr-proxy-secret'),e)).status,401);
 assert.equal((await readGeminiBudgetStatus(statusRequest('gateway-client-secret','POST'),e)).status,405);
 assert.equal(e.DB.rows.size,0);
 assert.equal((await reserveGeminiAttempt(meterRequest(),e)).status,204);
 for(let i=0;i<2;i++){const r=await readGeminiBudgetStatus(statusRequest(),e);assert.equal(r.status,200);assert.equal(r.headers.get('Cache-Control'),'no-store');const j=await r.json();assert.equal(j.limit,2);assert.equal(j.used,1);assert.equal(j.remaining,1);assert.equal(j.shared,true);assert.equal(j.unit,'gateway_requests');}
 assert.deepEqual([...e.DB.rows.values()],[1]);
 assert.equal((await readGeminiBudgetStatus(statusRequest(),env({DB:undefined}))).status,503);
 assert.equal((await readGeminiBudgetStatus(statusRequest(),env({PDFTR_FREE_WEEKLY_REQUEST_LIMIT:undefined}))).status,503);
});
test('public limits reader calls Gateway usage without using reserve, and rejects malformed or unavailable result',async()=>{
 const week={limit:10,used:4,remaining:6,week_start:'2026-11-22T15:00:00.000Z',reset_at:'2026-11-29T15:00:00.000Z',unit:'gateway_requests',shared:true};let calls=0;
 const e=env({GEMINI_GATEWAY:{fetch:async r=>{calls++;assert.equal(r.method,'GET');assert.equal(new URL(r.url).pathname,'/v1/usage');assert.equal(r.headers.get('Authorization'),'Bearer gateway-client-secret');return Response.json({client_id:'app-pdftr',free_shared_weekly_requests:{...week,private:'hidden'}});}}});
 assert.deepEqual(await readGatewayWeeklyUsage(e),week);assert.equal(calls,1);assert.equal(e.DB.rows.size,0);
 await assert.rejects(()=>readGatewayWeeklyUsage(env({GEMINI_GATEWAY:{fetch:async()=>Response.json({client_id:'app-pdftr',free_shared_weekly_requests:{...week,remaining:99}})}})));
 await assert.rejects(()=>readGatewayWeeklyUsage(env({GEMINI_GATEWAY:{fetch:async()=>new Response('unavailable',{status:503})}})));
});
