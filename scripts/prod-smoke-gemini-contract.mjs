// Release acceptance policy. This module makes no network calls.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
export const expectedModel='gemini-3.1-flash-lite';
export const expectedWeeklyLimit=20000;
const original='This is a production smoke test document';
const natural=n=>Number.isSafeInteger(n)&&n>=0;
const iso=s=>typeof s==='string'&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString()===s;
const equal=(value,expected,label)=>assert.ok(value===expected,label);
export function assertGeminiJob(job,attempts,expectedSha='') {
 assert.ok(job&&job.status==='completed','job not completed');
 equal(job.llm_source,'openai_compatible','unexpected source');
 equal(job.llm_model,expectedModel,'unexpected model');
 equal(job.llm_credential_mode,'free_fallback','unexpected credential mode');
 const m=job.execution_metadata;
 assert.ok(m&&m.route==='router'&&m.router_used===true&&m.provider==='router_mixed'&&m.engine==='OpenAICompatible','unexpected engine or fallback');
 if(expectedSha)equal(m.backend_git_sha,expectedSha,'unexpected backend revision');
 assert.ok(Array.isArray(attempts),'missing provider counters');
 const primary=attempts.filter(x=>x?.display_name==='Gemini Gateway'&&x.model===expectedModel&&x.provider_type==='openai_compatible');
 assert.ok(primary.length===1,'missing or ambiguous Gemini provider');
 const p=primary[0];
 assert.ok(natural(p.success_count)&&p.success_count>0&&p.total_requests===p.success_count&&p.failure_count===0&&p.rate_limit_count===0&&p.last_http_status===200,'Gemini counters incomplete or failed');
 for(const other of attempts.filter(x=>x!==p)){
  assert.ok(other&&other.total_requests===0&&other.success_count===0&&other.failure_count===0&&other.rate_limit_count===0,'unexpected other-provider traffic');
 }
 return {successCount:p.success_count};
}
export function assertWeeklyBudget(data){
 const q=data?.free_shared_weekly_requests;
 assert.ok(q&&q.limit===expectedWeeklyLimit&&natural(q.used)&&q.remaining===Math.max(0,q.limit-q.used)&&q.unit==='gateway_requests'&&q.shared===true&&iso(q.week_start)&&iso(q.reset_at)&&Date.parse(q.reset_at)-Date.parse(q.week_start)===604800000,'weekly budget unavailable or mismatched');
 return {used:q.used,remaining:q.remaining};
}
export function assertPdfBytes(bytes){
 assert.ok(Buffer.isBuffer(bytes)&&bytes.length>=128&&bytes.length<=20*1024*1024&&bytes.subarray(0,5).equals(Buffer.from('%PDF-')),'invalid PDF bytes');
 let info;
 try{info=execFileSync('pdfinfo',['-'],{input:bytes,encoding:'utf8',timeout:15000,maxBuffer:65536,stdio:['pipe','pipe','pipe']});}catch{throw Error('PDF parse failed');}
 assert.match(info,/^Pages:\s+1\s*$/m,'unexpected PDF page count');
}
export function assertTranslatedText(kind,text){
 assert.ok(kind==='translated'||kind==='bilingual','unexpected PDF kind');
 const normalized=String(text).normalize('NFKC').replace(/\s+/g,' ');
 const japanese=normalized.match(/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/gu)||[];
 const kana=normalized.match(/[\p{Script=Hiragana}\p{Script=Katakana}]/gu)||[];
 assert.ok(japanese.length>=12&&kana.length>=4,'missing Japanese translation');
 if(kind==='bilingual')assert.ok(normalized.includes(original),'bilingual original paragraph missing');
 else assert.ok(!normalized.includes(original),'translated PDF retained untranslated source paragraph');
}
export function assertTranslatedPdf(kind,bytes){
 assertPdfBytes(bytes);
 let text;
 try{text=execFileSync('pdftotext',['-','-'],{input:bytes,encoding:'utf8',timeout:15000,maxBuffer:1024*1024,stdio:['pipe','pipe','pipe']});}catch{throw Error('PDF text extraction failed');}
 assertTranslatedText(kind,text);
}
