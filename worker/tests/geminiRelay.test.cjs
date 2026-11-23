const test = require('node:test');
const assert = require('node:assert/strict');
const {proxyGeminiChat} = require('../.tmp/gemini-relay-test/geminiRelay.js');

const url='https://pdftr.oligami.workers.dev/internal/gemini/v1/chat/completions';
const body=JSON.stringify({model:'gemini-3-flash-preview',messages:[{role:'user',content:'Translate text'}],stream:true});
const makeRequest=(token='pdftr-proxy-secret')=>new Request(url,{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json','Accept':'text/event-stream','X-Irrelevant':'do-not-forward'},body});
const env=(overrides={})=>({PDFTR_GEMINI_PROXY_TOKEN:'pdftr-proxy-secret',GEMINI_GATEWAY_BEARER:'gateway-client-secret',...overrides});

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
 assert.equal(new URL(outboundRequest.url).pathname,'/v1/chat/completions');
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
