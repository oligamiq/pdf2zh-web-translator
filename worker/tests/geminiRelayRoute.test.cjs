const test=require('node:test');
const assert=require('node:assert/strict');
const {build}=require('esbuild');
const path=require('node:path');
const {pathToFileURL}=require('node:url');

test('PDFTR public Worker routes authenticated streaming request into internal Gemini service binding',async()=>{
 const root=path.resolve(__dirname,'..');
 const outfile=path.join(root,'.tmp','gemini-integration-worker.mjs');
 await build({entryPoints:[path.join(root,'src','index.ts')],outfile,platform:'browser',format:'esm',bundle:true,logLevel:'silent',target:'es2022'});
 const {default:worker}=await import(pathToFileURL(outfile).href+'?fresh='+Date.now());
 let calls=0,usageReads=0;
 const dbRows=new Map();
 const env={
  DB:{prepare(sql){return {bind(...args){return {async run(){const [week,cap]=args;const n=dbRows.get(week)||0;if(n>=cap)return {meta:{changes:0}};dbRows.set(week,n+1);return {meta:{changes:1}};},async first(){return {used:dbRows.get(args[0])||0};}}}}}},
  PDFTR_FREE_WEEKLY_REQUEST_LIMIT:'5',
  PUBLIC_FALLBACK_LLM_ENABLED:'true',PUBLIC_FALLBACK_LLM_SOURCE:'openai_compatible',PUBLIC_FALLBACK_LLM_BASE_URL:'https://pdftr.oligami.workers.dev/internal/gemini/v1',PUBLIC_FALLBACK_LLM_MODEL:'gemini-3.1-flash-lite',
  CORS_ORIGIN:'https://pdftr.pages.dev', PUBLIC_RATE_LIMIT_SALT:'test-salt',
  PDFTR_GEMINI_PROXY_TOKEN:'proxy-token-for-PC',GEMINI_GATEWAY_BEARER:'gateway-token',
  GEMINI_GATEWAY:{fetch:async request=>{
    if(new URL(request.url).pathname==='/v1/usage'){usageReads++;assert.equal(request.method,'GET');assert.equal(request.headers.get('Authorization'),'Bearer gateway-token');const status=await worker.fetch(new Request('https://pdftr.internal/internal/gemini/budget/status',{headers:{Authorization:'Bearer gateway-token'}}),env,{waitUntil(){}});assert.equal(status.status,200);return Response.json({client_id:'app-pdftr',free_shared_weekly_requests:await status.json()});}
    calls++;assert.equal(new URL(request.url).pathname,'/v1/pdftr/chat/completions');
    assert.equal(request.headers.get('Authorization'),'Bearer gateway-token');
    const reserve=await worker.fetch(new Request('https://pdftr.internal/internal/gemini/budget/reserve',{method:'POST',headers:{Authorization:'Bearer gateway-token'}}),env,{waitUntil(){}});assert.equal(reserve.status,204);
    return new Response('data: hello\\n\\ndata: [DONE]\\n\\n',{status:200,headers:{'Content-Type':'text/event-stream'}});}}
 };
 const req=(token)=>new Request('https://pdftr.oligami.workers.dev/internal/gemini/v1/chat/completions',{
  method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json','Accept':'text/event-stream'},
  body:JSON.stringify({model:'gemini-3.1-flash-lite',stream:true,messages:[{role:'user',content:'Hello'}]})
 });
 const badMeter=await worker.fetch(new Request('https://pdftr.internal/internal/gemini/budget/reserve',{method:'POST',headers:{Authorization:'Bearer proxy-token-for-PC'}}),env,{waitUntil(){}});assert.equal(badMeter.status,401);assert.equal(dbRows.size,0);
 const unauthorized=await worker.fetch(req('not-correct'),env,{waitUntil(){}});
 assert.equal(unauthorized.status,401);assert.equal(calls,0);
 const ok=await worker.fetch(req('proxy-token-for-PC'),env,{waitUntil(){}});
 assert.equal(ok.status,200);assert.equal(ok.headers.get('Content-Type'),'text/event-stream');
 assert.equal((await ok.text()).includes('[DONE]'),true);assert.equal(calls,1);
 const limitResponse=await worker.fetch(new Request('https://pdftr.oligami.workers.dev/limits'),env,{waitUntil(){}});
 assert.equal(limitResponse.status,200);
 const limitData=await limitResponse.json();assert.equal(usageReads,1);assert.deepEqual([...dbRows.values()],[1]);
 assert.equal(limitData.jobs_per_day,3);
 assert.deepEqual({
  limit:limitData.free_shared_weekly_requests?.limit,
  used:limitData.free_shared_weekly_requests?.used,
  remaining:limitData.free_shared_weekly_requests?.remaining,
  shared:limitData.free_shared_weekly_requests?.shared,
  unit:limitData.free_shared_weekly_requests?.unit
 },{limit:5,used:1,remaining:4,shared:true,unit:'gateway_requests'});
 // Staged protected trials must not publish a test-only budget as the live
 // public translation allowance while the public fallback is still Ollama.
 for(const overrides of [
  {PUBLIC_FALLBACK_LLM_BASE_URL:'https://ollama.com/v1',PUBLIC_FALLBACK_LLM_MODEL:'gemma4:31b-cloud'},
  {PUBLIC_FALLBACK_LLM_ENABLED:'false'},
  {PUBLIC_FALLBACK_LLM_SOURCE:'siliconflow_free'},
  {PUBLIC_FALLBACK_LLM_BASE_URL:undefined}
 ]){
  const r=await worker.fetch(new Request('https://pdftr.oligami.workers.dev/limits'),{...env,...overrides},{waitUntil(){}});
  assert.equal(r.status,200);assert.equal((await r.json()).free_shared_weekly_requests,null);
 }
 assert.equal(usageReads,1,'non-Gemini public route must not read or disclose test quota');
 const unavailable=await worker.fetch(new Request('https://pdftr.oligami.workers.dev/limits'),{...env,PDFTR_FREE_WEEKLY_REQUEST_LIMIT:undefined},{waitUntil(){}});
 assert.equal((await unavailable.json()).free_shared_weekly_requests,null);
 // The protected internal status remains usable without advertising the trial.
 const protectedTrial=await worker.fetch(new Request('https://pdftr.internal/internal/gemini/budget/status',{headers:{Authorization:'Bearer gateway-token'}}),{...env,PUBLIC_FALLBACK_LLM_BASE_URL:'https://ollama.com/v1'},{waitUntil(){}});
 assert.equal(protectedTrial.status,200);assert.equal((await protectedTrial.json()).used,1);
 assert.deepEqual([...dbRows.values()],[1]);

});
