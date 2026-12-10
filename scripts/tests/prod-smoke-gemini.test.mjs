import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import * as smokeContract from '../prod-smoke-gemini-contract.mjs';
const {assertGeminiJob,assertGeminiDeferredJob,assertWeeklyBudget,assertTranslatedText,assertPdfBytes,expectedModel,expectedWeeklyLimit}=smokeContract;
const sha='a'.repeat(40);
const fixture=()=>({job:{status:'completed',llm_source:'openai_compatible',llm_model:'gemini-3.1-flash-lite',llm_credential_mode:'free_fallback',execution_metadata:{route:'router',router_used:true,provider:'router_mixed',engine:'OpenAICompatible',backend_git_sha:sha}},attempts:[{display_name:'Gemini Gateway',model:'gemini-3.1-flash-lite',provider_type:'openai_compatible',total_requests:15,success_count:15,failure_count:0,rate_limit_count:0,last_http_status:200},{display_name:'SiliconFlow Free Fallback',model:'',provider_type:'siliconflow_free',total_requests:0,success_count:0,failure_count:0,rate_limit_count:0}]});
test('accepts only completed Gemini job with actual successful provider counters',()=>{const {job,attempts}=fixture();assert.equal(assertGeminiJob(job,attempts,sha).successCount,15);});
test('rejects the old Ollama router and native fallback, and zero or missing stats',()=>{for(const mutate of [x=>x.job.llm_model='gemma4:31b-cloud',x=>x.job.execution_metadata={route:'pdf2zh_native',router_used:false,provider:'siliconflow_free',engine:'SiliconFlowFree',backend_git_sha:sha},x=>x.attempts[0].display_name='Public Free Tier',x=>{x.attempts[0].total_requests=0;x.attempts[0].success_count=0;},x=>x.attempts=[],x=>x.job.execution_metadata.backend_git_sha='old',x=>x.job.llm_credential_mode='byok',x=>x.job.status='running',x=>x.attempts[0].model='other',x=>x.attempts[0].success_count=undefined]){const x=fixture();mutate(x);assert.throws(()=>assertGeminiJob(x.job,x.attempts,sha));}});
test('rejects partial Gemini failures and actual other-provider traffic',()=>{for(const mutate of [x=>{x.attempts[0].failure_count=1;x.attempts[0].success_count=14;},x=>x.attempts[0].rate_limit_count=1,x=>x.attempts[1].total_requests=1,x=>x.attempts[1].success_count=1,x=>x.attempts[0].last_http_status=429]){const x=fixture();mutate(x);assert.throws(()=>assertGeminiJob(x.job,x.attempts,sha));}});
test('checks authoritative configured weekly quota rather than trusting absent or trial data',()=>{const q={limit:20000,used:123,remaining:19877,week_start:'2026-11-22T15:00:00.000Z',reset_at:'2026-11-29T15:00:00.000Z',unit:'gateway_requests',shared:true};assert.doesNotThrow(()=>assertWeeklyBudget({free_shared_weekly_requests:q}));for(const x of [null,{status:'unavailable'},{...q,limit:200},{...q,remaining:20000},{...q,used:-1},{...q,shared:false},{...q,reset_at:q.week_start}])assert.throws(()=>assertWeeklyBudget({free_shared_weekly_requests:x}));});
test('release expectations match checked-in public route and owner-approved cap',()=>{const conf=readFileSync(new URL('../../worker/wrangler.toml',import.meta.url),'utf8');assert.match(conf,new RegExp('^PUBLIC_FALLBACK_LLM_MODEL = "'+expectedModel.replaceAll('.','\\.')+'"$','m'));assert.match(conf,new RegExp('^PDFTR_FREE_WEEKLY_REQUEST_LIMIT = "'+expectedWeeklyLimit+'"$','m'));});
test('PDF outputs must contain a real PDF and Japanese translation text, not just an HTTP content-type',()=>{const input=readFileSync(new URL('../fixtures/smoke-paragraph.pdf',import.meta.url));assert.doesNotThrow(()=>assertPdfBytes(input));assert.throws(()=>assertPdfBytes(Buffer.from('not a pdf')));assert.throws(()=>assertPdfBytes(Buffer.from('%PDF-1.4\nnot an actual file')));const ja='これは本番環境のスモークテスト文書です。翻訳処理が正常に動作することを確認します。';const en='This is a production smoke test document. It contains one short paragraph for translation.';assert.doesNotThrow(()=>assertTranslatedText('translated',ja));assert.doesNotThrow(()=>assertTranslatedText('bilingual',en+'\n'+ja));assert.throws(()=>assertTranslatedText('translated',en));assert.throws(()=>assertTranslatedText('bilingual',ja));assert.throws(()=>assertTranslatedText('bilingual',en));assert.throws(()=>assertTranslatedText('translated',ja+'\n'+en));});


function deferredFixture(phase='waiting_provider') {
 const x=fixture();
 x.job.status='queued';x.job.progress_phase=phase;x.job.active_provider_name='Gemini Gateway';
 x.attempts[0].total_requests=1;x.attempts[0].success_count=0;
 x.attempts[0].failure_count=1;x.attempts[0].last_http_status=phase==='waiting_provider'?503:429;
 x.attempts[0].rate_limit_count=phase==='waiting_quota'?1:0;
 return x;
}
test('Gemini HTTP503 deferred state is a distinct, strictly validated result, not a 5 minute stall',()=>{
 const {job,attempts}=deferredFixture();
 assert.deepEqual(assertGeminiDeferredJob(job,attempts,sha),{kind:'gemini_provider_deferred',httpStatus:503,failedRequests:1});
});
test('Gemini 429 quota defer gets its own failure code, separate from provider outage',()=>{
 const {job,attempts}=deferredFixture('waiting_quota');
 assert.deepEqual(assertGeminiDeferredJob(job,attempts,sha),{kind:'gemini_quota_deferred',httpStatus:429,failedRequests:1});
});
test('waiting state cannot excuse native fallback, forged route, bad model or missing 503 evidence',()=>{
 for(const mutate of [
  x=>x.job.status='completed', x=>x.job.progress_phase='processing',
  x=>x.job.active_provider_name='SiliconFlow Free Fallback',
  x=>x.job.execution_metadata.router_used=false,
  x=>x.job.execution_metadata.backend_git_sha='wrong',
  x=>x.job.llm_model='gemini-3.5-flash',
  x=>x.attempts[0].last_http_status=200,
  x=>x.attempts[0].failure_count=0,
  x=>x.attempts[0].total_requests=0,
  x=>x.attempts[1].total_requests=1,
  x=>x.attempts[0].display_name='Other Gateway',
 ]){
  const x=deferredFixture();mutate(x);
  assert.throws(()=>assertGeminiDeferredJob(x.job,x.attempts,sha));
 }
});
test('scheduled smoke must not require unrelated backend Git SHA and must classify deferred outcomes',()=>{
 const workflow=readFileSync(new URL('../../.github/workflows/prod-smoke.yml',import.meta.url),'utf8');
 assert.match(workflow,/EXPECTED_GIT_SHA:\s*\$\{\{\s*inputs\.expected_git_sha\s*\}\}/);
 assert.doesNotMatch(workflow,/expected_git_sha\s*\|\|\s*github\.sha/);
 assert.ok(workflow.includes('Backend SHA check: ${EXPECTED_GIT_SHA:-not-pinned}'), 'a missing expected SHA must be visibly unpinned');
 assert.ok(workflow.includes('Workflow revision: ${{ github.sha }}'), 'report workflow source revision separately');
 for(const code of ['gemini_provider_deferred','gemini_quota_deferred']){
  assert.ok(workflow.includes(code),code+' missing from CI failure-code recorder');
 }
 const smoke=readFileSync(new URL('../prod-smoke-siliconflow.mjs',import.meta.url),'utf8');
 assert.ok(smoke.includes('assertGeminiDeferredJob(jobData,attempts'), 'smoke must validate server proof of wait state');
});

test('CI installs only declared Python control-plane dependencies before executing agent unit tests',()=>{
 const ci=readFileSync(new URL('../../.github/workflows/ci.yml',import.meta.url),'utf8');
 const req=readFileSync(new URL('../../pc-api-python/requirements.txt',import.meta.url),'utf8');
 assert.ok(ci.includes('actions/setup-python@v5'));
 assert.match(ci,/python-version:\s*'3\.11'/);
 const step=ci.indexOf('Install Python agent test dependencies');
 const run=ci.indexOf('Unit tests and type checks');
 assert.ok(step>0&&run>step,'dependency setup must precede npm test');
 for(const pkg of ['fastapi','httpx','aiofiles','cryptography']){
  assert.ok(req.includes(pkg),'not an existing declared dependency: '+pkg);
  assert.ok(ci.slice(step,run).includes(pkg),'missing CI agent test dependency: '+pkg);
 }
});


test('CI must prepare writable agent data directory before running Python tests',()=>{
 const ci=readFileSync(new URL('../../.github/workflows/ci.yml',import.meta.url),'utf8');
 const setup=ci.indexOf('Prepare isolated agent test storage');
 const tests=ci.indexOf('Unit tests and type checks');
 assert.ok(setup>0&&setup<tests,'Python test storage must be prepared before tests');
 assert.match(ci.slice(setup,tests),/\/data/);
});
