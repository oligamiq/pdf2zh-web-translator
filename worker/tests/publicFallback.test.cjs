const test = require('node:test');
const assert = require('node:assert/strict');
const { publicFallbackConfigError, publicFallbackProviderPlan, publicFallbackApiKeys, publicFallbackProviderTuning, publicFallbackRouteReady } = require('../.tmp/public-fallback-test/publicFallback.js');

// The chosen translation model must be the staged PDFTR Worker default, not only a test fixture.
test('staged PDFTR Gemini fallback uses selected 3.1 Flash-Lite model',()=>{
 const {readFileSync}=require('node:fs');
 const config=readFileSync(require('node:path').join(__dirname,'../wrangler.toml'),'utf8');
 assert.match(config,/^PUBLIC_FALLBACK_LLM_MODEL\s*=\s*"gemini-3\.1-flash-lite"\s*$/m);
});

test('production worker stays enabled but inactive version previews are disabled',()=>{
 const config=require('node:fs').readFileSync(require('node:path').join(__dirname,'../wrangler.toml'),'utf8');
 assert.match(config,/^workers_dev\s*=\s*true\s*$/m);
 assert.match(config,/^preview_urls\s*=\s*false\s*$/m);
});

test('siliconflow_free needs no endpoint, model, or API key', () => {
  assert.equal(publicFallbackConfigError('siliconflow_free', undefined, undefined, false), null);
  assert.deepEqual(publicFallbackProviderPlan('siliconflow_free', undefined, undefined, 0), [{
    displayName: 'SiliconFlow Free', providerType: 'siliconflow_free', baseUrl: '', model: '', priority: 1, usesServerApiKey: false, serverApiKeyIndex: null,
  }]);
});

test('two Ollama Cloud credentials are tried before native free fallback', () => {
  const plan = publicFallbackProviderPlan('openai_compatible', 'https://ollama.com/v1', 'gemma4:31b-cloud', 2);
  assert.equal(plan.length, 3);
  assert.deepEqual(plan.map(p => [p.providerType, p.priority, p.usesServerApiKey, p.serverApiKeyIndex]), [
    ['openai_compatible', 1, true, 0],
    ['openai_compatible', 2, true, 1],
    ['siliconflow_free', 3, false, null],
  ]);
});

test('generic OpenAI-compatible primary still requires endpoint, model, and API key', () => {
  assert.equal(publicFallbackConfigError('openai_compatible', undefined, undefined, false), 'missing_endpoint_or_model');
  assert.equal(publicFallbackConfigError('openai_compatible', 'https://example.invalid/v1', 'model', false), 'missing_api_key');
  assert.equal(publicFallbackConfigError('openai_compatible', 'https://example.invalid/v1', 'model', true), null);
});

test('missing source is rejected', () => {
  assert.equal(publicFallbackConfigError(undefined, undefined, undefined, false), 'missing_source');
});


test('Gemma endpoint uses only its own Google credential, never legacy Ollama keys', () => {
  const env = { PUBLIC_FALLBACK_LLM_API_KEY: 'legacy1', PUBLIC_FALLBACK_LLM_API_KEY_2: 'legacy2', PUBLIC_FALLBACK_GEMINI_API_KEY: 'google-key' };
  const endpoint = 'https://generativelanguage.googleapis.com/v1beta/openai/';
  assert.deepEqual(publicFallbackApiKeys(endpoint, env), ['google-key']);
  assert.deepEqual(publicFallbackApiKeys(endpoint, {...env, PUBLIC_FALLBACK_GEMINI_API_KEY: undefined}), []);
  assert.deepEqual(publicFallbackApiKeys('https://ollama.com/v1', env), ['legacy1', 'legacy2']);
  assert.deepEqual(publicFallbackApiKeys('https://generativelanguage.googleapis.com.evil.example/v1beta/openai', env), []);
});

test('PDFTR worker proxy uses its isolated token, never any Google API key or Ollama credential',()=>{
 const host='https://pdftr.oligami.workers.dev/internal/gemini/v1';
 const secrets={
  PDFTR_GEMINI_PROXY_TOKEN:'pdftr-proxy-token',
  PUBLIC_FALLBACK_LLM_API_KEY:'old-ollama-1',
  PUBLIC_FALLBACK_LLM_API_KEY_2:'old-ollama-2',
  PUBLIC_FALLBACK_GEMINI_API_KEY:'direct-google-key'
 };
 assert.deepEqual(publicFallbackApiKeys(host,secrets),['pdftr-proxy-token']);
 assert.deepEqual(publicFallbackApiKeys(host+'/',secrets),['pdftr-proxy-token']);
 assert.deepEqual(publicFallbackApiKeys('https://pdftr.oligami.workers.dev.evil.example/internal/gemini/v1',secrets),[]);
 assert.deepEqual(publicFallbackApiKeys(host,{...secrets,PDFTR_GEMINI_PROXY_TOKEN:undefined}),[]);
 const providers=publicFallbackProviderPlan('openai_compatible',host,'gemini-3.1-flash-lite',1);
 assert.deepEqual(providers.map(p=>p.providerType),['openai_compatible','siliconflow_free']);
 assert.equal(providers[0].serverApiKeyIndex,0);
 assert.equal(providers[0].displayName,'Gemini Gateway');
});


test('PDFTR gateway uses low reasoning effort and longer timeout to avoid truncated translations',()=>{
 assert.deepEqual(publicFallbackProviderTuning('https://pdftr.oligami.workers.dev/internal/gemini/v1'),{timeoutSeconds:120,reasoningEffort:'low'});
 assert.deepEqual(publicFallbackProviderTuning('https://ollama.com/v1'),{timeoutSeconds:null,reasoningEffort:null});
 assert.deepEqual(publicFallbackProviderTuning('https://generativelanguage.googleapis.com/v1beta/openai'),{timeoutSeconds:null,reasoningEffort:null});
});


test('Gemini relay config requires both tokens and a service binding before public jobs are accepted',()=>{
 const base='https://pdftr.oligami.workers.dev/internal/gemini/v1';
 assert.equal(publicFallbackRouteReady(base,{PDFTR_GEMINI_PROXY_TOKEN:'proxy',GEMINI_GATEWAY_BEARER:'gateway',GEMINI_GATEWAY:{fetch(){}}}),true);
 assert.equal(publicFallbackRouteReady(base,{PDFTR_GEMINI_PROXY_TOKEN:'proxy',GEMINI_GATEWAY:{fetch(){}}}),false);
 assert.equal(publicFallbackRouteReady(base,{PDFTR_GEMINI_PROXY_TOKEN:'proxy',GEMINI_GATEWAY_BEARER:'gateway'}),false);
 assert.equal(publicFallbackRouteReady('https://ollama.com/v1',{}),true);
});
