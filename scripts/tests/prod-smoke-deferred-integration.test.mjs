import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {spawn} from 'node:child_process';
import {mkdtemp,readFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {once} from 'node:events';

const script=fileURLToPath(new URL('../prod-smoke-siliconflow.mjs',import.meta.url));
const weekly={limit:20000,used:202,remaining:19798,week_start:'2026-12-06T15:00:00.000Z',reset_at:'2026-12-13T15:00:00.000Z',unit:'gateway_requests',shared:true};
const sha='0'.repeat(40);

async function verifyDeferScript({phase,status}) {
 const accessed=[],scriptCwd=await mkdtemp(join(tmpdir(),'pdftr-smoke-defer-test-'));
 let deleted=false;
 const job={id:'synthetic-test',status:'queued',progress_percent:0,progress_phase:phase,active_provider_name:'Gemini Gateway',
  llm_source:'openai_compatible',llm_model:'gemini-3.1-flash-lite',llm_credential_mode:'free_fallback',
  execution_metadata:{route:'router',router_used:true,provider:'router_mixed',engine:'OpenAICompatible',backend_git_sha:sha}};
 const snapshots=[
  {display_name:'Gemini Gateway',model:'gemini-3.1-flash-lite',provider_type:'openai_compatible',total_requests:1,success_count:0,failure_count:1,rate_limit_count:status===429?1:0,last_http_status:status},
  {display_name:'SiliconFlow Free Fallback',model:'',provider_type:'siliconflow_free',total_requests:0,success_count:0,failure_count:0,rate_limit_count:0},
 ];
 const server=createServer(async(req,res)=>{
  const url=new URL(req.url,'http://test.local');accessed.push(`${req.method} ${url.pathname}`);
  const send=(code,body)=>{res.writeHead(code,{'content-type':'application/json'});res.end(JSON.stringify(body));};
  if(req.method==='GET'&&url.pathname==='/health/pc-api')return send(200,{ok:true});
  if(req.method==='GET'&&url.pathname==='/limits')return send(200,{free_shared_weekly_requests:weekly});
  if(req.method==='POST'&&url.pathname==='/internal/smoke/job'){
   if(req.headers['x-smoke-token']!=='synthetic-test-token')return send(401,{error:'unauthorized'});
   req.resume();return send(200,{id:job.id,receipt:'private-synthetic-receipt'});
  }
  if(url.pathname===`/public/jobs/${job.id}`){
   if(req.method==='DELETE'){deleted=true;return send(200,{success:true});}
   return deleted?send(403,{error:'deleted'}):send(200,job);
  }
  if(req.method==='GET'&&url.pathname===`/public/jobs/${job.id}/attempts`)return send(200,snapshots);
  send(404,{error:'unknown_path'});
 });
 try{
  server.listen(0,'127.0.0.1');await once(server,'listening');
  const port=server.address().port;
  const child=spawn(process.execPath,[script],{cwd:scriptCwd,env:{...process.env,PROD_WORKER_URL:`http://127.0.0.1:${port}`,PROD_SMOKE_TOKEN:'synthetic-test-token',EXPECTED_GIT_SHA:''},stdio:['ignore','pipe','pipe']});
  let output='';for(const part of [child.stdout,child.stderr])part.on('data',b=>{output+=b.toString();});
  const abort=setTimeout(()=>child.kill('SIGKILL'),15000);const [exit]=await once(child,'close');clearTimeout(abort);
  const summary=await readFile(join(scriptCwd,'smoke-summary.md'),'utf8');
  assert.equal(exit,1,output);
  assert.match(output, new RegExp(status===503?'gemini_provider_deferred':'gemini_quota_deferred'));
  assert.doesNotMatch(output,/job_timeout|unknown_error/);
  assert.match(summary,/Verified state.*queued/);
  assert.ok(deleted,'synthetic job was not deleted');
  assert.ok(accessed.some(x=>x==='DELETE /public/jobs/synthetic-test'),'DELETE missing');
  assert.equal(accessed.filter(x=>x==='GET /public/jobs/synthetic-test').length>=2,true,'deletion readback missing');
 }finally{
  server.close();await rm(scriptCwd,{recursive:true,force:true});
 }
}

test('actual smoke runner promptly diagnoses verified provider 503 and cleans up',()=>verifyDeferScript({phase:'waiting_provider',status:503}));
test('actual smoke runner promptly diagnoses verified quota 429 and cleans up',()=>verifyDeferScript({phase:'waiting_quota',status:429}));
