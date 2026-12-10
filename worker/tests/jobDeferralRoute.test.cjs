const test = require('node:test');
const assert = require('node:assert/strict');
const {DatabaseSync} = require('node:sqlite');
const {build} = require('esbuild');
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');

async function makeWorker() {
  const root = path.resolve(__dirname, '..');
  const outfile = path.join(root, '.tmp', 'job-deferral-integration-worker.mjs');
  await build({entryPoints:[path.join(root, 'src', 'index.ts')], outfile, platform:'browser',
    format:'esm', bundle:true, logLevel:'silent', target:'es2022'});
  return (await import(pathToFileURL(outfile).href + '?test=' + Date.now())).default;
}

function createDB(full = false) {
  const sqlite = new DatabaseSync(':memory:');
  if(full) sqlite.exec(fs.readFileSync(path.resolve(__dirname,"../schema.sql"),"utf8"));
  else sqlite.exec(`
    CREATE TABLE jobs (
      id TEXT PRIMARY KEY, user_id TEXT, original_filename TEXT, llm_source TEXT, llm_base_url TEXT,
      llm_model TEXT, encrypted_api_key_snapshot TEXT, api_key_snapshot_iv TEXT,
      owner_type TEXT NOT NULL DEFAULT 'firebase', created_at DATETIME DEFAULT CURRENT_TIMESTAMP, public_client_hash TEXT, public_ip_hash TEXT, public_receipt_hash TEXT,
      public_expires_at TEXT, file_size_bytes INTEGER, turnstile_verified INTEGER,
      llm_credential_mode TEXT, target_language TEXT, status TEXT,
      worker_id TEXT, claimed_at TEXT, started_at TEXT, finished_at TEXT,
      deleted_at TEXT, download_expires_at TEXT, progress_percent INTEGER DEFAULT 0,
      progress_phase TEXT, progress_message TEXT, error_message TEXT,
      deferred_until TEXT, defer_count INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE job_api_provider_snapshots (id TEXT PRIMARY KEY, job_id TEXT, priority INTEGER);
  `);
  const db = {
    prepare(sql) {
      const bound=(args=[])=>({
        async run() {return {meta:{changes:sqlite.prepare(sql).run(...args).changes}};},
        async first() {return sqlite.prepare(sql).get(...args) ?? null;},
        async all() {return {results:sqlite.prepare(sql).all(...args)};},
      });
      return {bind:(...args)=>bound(args), ...bound()};
    },
    async batch(statements) {
      const out = [];
      for(const stmt of statements) out.push(await stmt.run());
      return out;
    }
  };
  return {db, sqlite};
}
const req=(path,token='agent-secret',body={})=>new Request('https://pdftr.oligami.workers.dev'+path,{
  method:'POST', headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
  body:JSON.stringify(body)
});

test('delete marks a queued job deleting before storage cleanup and remains retryable after active writer', async()=>{
 const worker=await makeWorker(),{db,sqlite}=createDB();
 let privateCalls=0;
 const env={DB:db, AUTH_MODE:'mock', FIREBASE_PROJECT_ID:'test-project',
   CORS_ORIGIN:'https://pdftr.pages.dev',
   PC_API_VPC:{fetch:async()=>{
     privateCalls++;
     assert.equal(sqlite.prepare("SELECT status FROM jobs WHERE id='delete_queued'").get().status,'deleting',
       'queue must be tombstoned before asking PC to remove files');
     return new Response('',{status:privateCalls===1?409:200});
   }}
 };
 sqlite.prepare("INSERT INTO jobs(id,user_id,status,original_filename,owner_type) VALUES('delete_queued','mock-user-123','queued','synthetic.pdf','firebase')").run();
 const deletion=new Request('https://pdftr.oligami.workers.dev/jobs/delete_queued',
      {method:'DELETE',headers:{Authorization:'Bearer mock-test'}});
 const first=await worker.fetch(deletion,env,{});
 assert.equal(first.status,202);
 let state=sqlite.prepare("SELECT status,deleted_at FROM jobs WHERE id='delete_queued'").get();
 assert.equal(state.status,'deleting');assert.equal(state.deleted_at,null);
 const claim=await worker.fetch(req('/agent/claim','agent-secret',{worker_id:'new-agent'}),
    {...env,AGENT_TOKEN:'agent-secret'},{});
 assert.equal((await claim.json()).job,null,'deleted jobs must never be reclaimed');
 const second=await worker.fetch(deletion,env,{});
 assert.equal(second.status,200);
 state=sqlite.prepare("SELECT status,deleted_at FROM jobs WHERE id='delete_queued'").get();
 assert.equal(state.status,'deleted');assert.ok(state.deleted_at);
 assert.equal(privateCalls,2);
 sqlite.close();
});

test('public receipt delete also tombstones before storage cleanup and allows pending retry',async()=>{
 const crypto=require('node:crypto');
 const worker=await makeWorker(),{db,sqlite}=createDB();
 const receipt='synthetic-only-secret-receipt';
 const secret='synthetic-receipt-signing-secret';
 const digest=crypto.createHmac('sha256',secret).update(receipt).digest('hex');
 let attempts=0;
 const env={DB:db,RECEIPT_SIGNING_SECRET:secret,CORS_ORIGIN:'https://pdftr.pages.dev',
   PC_API_VPC:{fetch:async()=>{
     attempts++;
     assert.equal(sqlite.prepare("SELECT status FROM jobs WHERE id='public_delete'").get().status,'deleting');
     return new Response('',{status:attempts===1?409:200});
   }}
 };
 sqlite.prepare("INSERT INTO jobs(id,user_id,status,original_filename,owner_type,public_expires_at,public_receipt_hash) VALUES('public_delete','guest','queued','synthetic.pdf','public',datetime('now','+15 minutes'),?)").run(digest);
 const url='https://pdftr.oligami.workers.dev/public/jobs/public_delete?receipt='+encodeURIComponent(receipt);
 const call=()=>worker.fetch(new Request(url,{method:'DELETE'}),env,{});
 const pending=await call();
 assert.equal(pending.status,202);
 assert.equal(sqlite.prepare("SELECT status FROM jobs WHERE id='public_delete'").get().status,'deleting');
 const done=await call();
 assert.equal(done.status,200);
 assert.ok(sqlite.prepare("SELECT deleted_at FROM jobs WHERE id='public_delete'").get().deleted_at);
 assert.equal(attempts,2);
 sqlite.close();
});

test('quota deferral accepts the original claim token after progress updates the heartbeat', async()=>{
 const worker=await makeWorker(),{db,sqlite}=createDB();
 sqlite.exec('ALTER TABLE jobs ADD COLUMN log_tail TEXT; ALTER TABLE jobs ADD COLUMN execution_metadata TEXT; ALTER TABLE jobs ADD COLUMN active_provider_name TEXT;');
 const env={DB:db,AGENT_TOKEN:'agent-secret',CORS_ORIGIN:'https://pdftr.pages.dev'};
 sqlite.prepare("INSERT INTO jobs(id,status,original_filename,owner_type,progress_percent) VALUES('lease_heartbeat','queued','example.pdf','firebase',0)").run();
 const claim=await worker.fetch(req('/agent/claim','agent-secret',{worker_id:'test-agent'}),env,{});
 assert.equal(claim.status,200,await claim.clone().text());
 const job=(await claim.json()).job;
 assert.equal(job.id,'lease_heartbeat');
 const originalToken=job.claimed_at;
 await new Promise(resolve=>setTimeout(resolve,20));
 const heartbeat=await worker.fetch(req('/agent/jobs/lease_heartbeat/progress','agent-secret',{
   status:'running',progress_percent:60,progress_phase:'processing'
 }),env,{});
 assert.equal(heartbeat.status,200,await heartbeat.clone().text());
 const before=sqlite.prepare("SELECT claimed_at,started_at,status FROM jobs WHERE id='lease_heartbeat'").get();
 assert.equal(before.status,'running');
 assert.equal(before.started_at,originalToken,'claim timestamp is a stable lease identity');
 assert.notEqual(before.claimed_at,originalToken,'progress must advance the heartbeat timestamp');
 const response=await worker.fetch(req('/agent/jobs/lease_heartbeat/defer','agent-secret',{
   reason:'quota_exhausted',retry_after_seconds:60,worker_id:'test-agent',claimed_at:originalToken
 }),env,{});
 assert.equal(response.status,200,await response.clone().text());
 const after=sqlite.prepare("SELECT status,progress_percent,progress_phase,defer_count FROM jobs WHERE id='lease_heartbeat'").get();
 assert.equal(after.status,'queued');
 assert.equal(after.progress_phase,'waiting_quota');
 assert.equal(after.progress_percent,60);
 assert.equal(after.defer_count,1);
 sqlite.close();
});

test('quota exhaustion persists a deferred job that is unclaimable until its deadline', async()=>{
 const worker = await makeWorker(),{db,sqlite}=createDB();
 const env={DB:db, AGENT_TOKEN:'agent-secret', CORS_ORIGIN:'https://pdftr.pages.dev'};
 sqlite.prepare("INSERT INTO jobs(id,status,original_filename,owner_type,progress_percent,progress_phase,worker_id,claimed_at) VALUES('job_a','running','example.pdf','firebase',67,'processing','test-agent',datetime('now'))").run();
 sqlite.prepare("UPDATE jobs SET started_at=claimed_at WHERE id='job_a'").run();
 const claimedAt = sqlite.prepare("SELECT claimed_at FROM jobs WHERE id='job_a'").get().claimed_at;
 const identity={worker_id:'test-agent',claimed_at:claimedAt};
 const url='/agent/jobs/job_a/defer';
 assert.equal((await worker.fetch(req(url,'bad',{reason:'quota_exhausted',retry_after_seconds:900,...identity}),env,{})).status,401);
 for(const input of [{reason:'other',retry_after_seconds:900},{reason:'quota_exhausted',retry_after_seconds:0},{reason:'quota_exhausted',retry_after_seconds:604801},{reason:'quota_exhausted',retry_after_seconds:'900'},{reason:'quota_exhausted',retry_after_seconds:1.5}]){
   const bad=await worker.fetch(req(url,'agent-secret',{...input,...identity}),env,{});
   assert.equal(bad.status,400,JSON.stringify(input));
 }
 const forged=await worker.fetch(req(url,'agent-secret',{reason:'quota_exhausted',retry_after_seconds:900,worker_id:'other',claimed_at:claimedAt}),env,{});
 assert.equal(forged.status,409);
 const stale=await worker.fetch(req(url,'agent-secret',{reason:'quota_exhausted',retry_after_seconds:900,worker_id:'test-agent',claimed_at:'2000-01-01T00:00:00.000Z'}),env,{});
 assert.equal(stale.status,409);
 const ok=await worker.fetch(req(url,'agent-secret',{reason:'quota_exhausted',retry_after_seconds:900,...identity}),env,{});
 assert.equal(ok.status,200,await ok.text());
 const state=sqlite.prepare("SELECT status,progress_percent,progress_phase,worker_id,claimed_at,deferred_until,defer_count FROM jobs WHERE id='job_a'").get();
 assert.equal(state.status,'queued');
 assert.equal(state.progress_percent,67);
 assert.equal(state.progress_phase,'waiting_quota');
 assert.equal(state.claimed_at,null);
 assert.equal(state.defer_count,1);
 assert.ok(Date.parse(state.deferred_until)>Date.now()+800000);
 assert.equal((await worker.fetch(req('/agent/claim','agent-secret',{worker_id:'test-agent'}),env,{})).status,200);
 const tooEarly=await worker.fetch(req('/agent/claim','agent-secret',{worker_id:'test-agent'}),env,{});
 assert.equal((await tooEarly.json()).job,null);
 sqlite.prepare("UPDATE jobs SET deferred_until=datetime('now', '-1 minute') WHERE id='job_a'").run();
 const due=await worker.fetch(req('/agent/claim','agent-secret',{worker_id:'test-agent'}),env,{});
 const resumed=(await due.json()).job;
 assert.equal(resumed?.id,'job_a');
 assert.equal(typeof resumed?.claimed_at,'string');
 const claimed=sqlite.prepare("SELECT status,worker_id,deferred_until,defer_count,progress_message FROM jobs WHERE id='job_a'").get();
 assert.match(claimed.progress_message,/quota/i);
 assert.equal(claimed.status,'running');
 assert.equal(claimed.worker_id,'test-agent');
 assert.equal(claimed.deferred_until,null);
 assert.equal(claimed.defer_count,1);
 sqlite.prepare("UPDATE jobs SET status='completed' WHERE id='job_a'").run();
 const duplicated=await worker.fetch(req(url,'agent-secret',{reason:'quota_exhausted',retry_after_seconds:60,...identity}),env,{});
 assert.equal(duplicated.status,409);
 sqlite.close();
});

test('agent claim includes trusted privacy expiration metadata for encrypted per-job cache', async()=>{
 const worker=await makeWorker(),{db,sqlite}=createDB();
 const env={DB:db,AGENT_TOKEN:'agent-secret',CORS_ORIGIN:'https://pdftr.pages.dev'};
 sqlite.prepare("INSERT INTO jobs(id,status,original_filename,owner_type,public_expires_at) VALUES('guest_claim','queued','synthetic.pdf','public',datetime('now','+10 hours'))").run();
 const row=sqlite.prepare("SELECT created_at,public_expires_at FROM jobs WHERE id='guest_claim'").get();
 const res=await worker.fetch(req('/agent/claim','agent-secret',{worker_id:'cache-agent'}),env,{});
 assert.equal(res.status,200);
 const claimed=(await res.json()).job;
 assert.equal(claimed.id,'guest_claim');
 assert.equal(claimed.owner_type,'public');
 assert.equal(claimed.public_expires_at,row.public_expires_at);
 assert.equal(claimed.created_at,row.created_at);
 sqlite.close();
});

test('public guest job cannot be deferred beyond its 24-hour receipt expiry', async()=>{
 const worker=await makeWorker(),{db,sqlite}=createDB();
 const env={DB:db,AGENT_TOKEN:'agent-secret',CORS_ORIGIN:'https://pdftr.pages.dev'};
 sqlite.prepare("INSERT INTO jobs(id,status,original_filename,owner_type,public_expires_at,worker_id,claimed_at,progress_percent) VALUES('near_expiry','running','synthetic.pdf','public',datetime('now','+5 minutes'),'test-agent',datetime('now'),43)").run();
 sqlite.prepare("UPDATE jobs SET started_at=claimed_at WHERE id='near_expiry'").run();
 const lease=sqlite.prepare("SELECT claimed_at FROM jobs WHERE id='near_expiry'").get().claimed_at;
 const r=await worker.fetch(req('/agent/jobs/near_expiry/defer','agent-secret',{
   reason:'quota_exhausted',retry_after_seconds:900,worker_id:'test-agent',claimed_at:lease
 }),env,{});
 assert.equal(r.status,409,await r.text());
 const state=sqlite.prepare("SELECT status,deferred_until,defer_count,progress_percent FROM jobs WHERE id='near_expiry'").get();
 assert.equal(state.status,'running');
 assert.equal(state.deferred_until,null);
 assert.equal(state.defer_count,0);
 assert.equal(state.progress_percent,43);
 sqlite.close();
});

test('expired public jobs do not resume on quota deadline', async()=>{
 const worker=await makeWorker(),{db,sqlite}=createDB();
 const env={DB:db,AGENT_TOKEN:'agent-secret',CORS_ORIGIN:'https://pdftr.pages.dev'};
 sqlite.prepare("INSERT INTO jobs(id,status,original_filename,owner_type,public_expires_at,deferred_until) VALUES('expired','queued','example.pdf','public',datetime('now','-1 minute'),datetime('now','-2 minute'))").run();
 const r=await worker.fetch(req('/agent/claim','agent-secret',{worker_id:'test'}),env,{});
 assert.equal((await r.json()).job,null);
 const s=sqlite.prepare("SELECT status,progress_phase FROM jobs WHERE id='expired'").get();
 assert.equal(s.status,'failed');assert.equal(s.progress_phase,'failed');
 sqlite.close();
});

test('quota deferral migration applies to existing D1 job schema',()=>{
 const root=path.resolve(__dirname,'..');
 const legacy=new DatabaseSync(':memory:');
 legacy.exec('CREATE TABLE jobs (id TEXT PRIMARY KEY, status TEXT NOT NULL);');
 legacy.exec(fs.readFileSync(path.join(root,'migrations','0018_quota_deferred_jobs.sql'),'utf8'));
 const names=legacy.prepare("PRAGMA table_info(jobs)").all().map(c=>c.name);
 assert.ok(names.includes('deferred_until'));
 assert.ok(names.includes('defer_count'));
 legacy.close();
 const latest=new DatabaseSync(':memory:');
 latest.exec(fs.readFileSync(path.join(root,'schema.sql'),'utf8'));
 const current=latest.prepare("PRAGMA table_info(jobs)").all().map(c=>c.name);
 assert.ok(current.includes('deferred_until'));
 assert.ok(current.includes('defer_count'));
 assert.ok(latest.prepare("PRAGMA index_list(jobs)").all().some(index=>index.name==='idx_jobs_deferred_until'));
 latest.close();
});

test('authenticated agent reconciles durable deletion tombstones after disconnect, including expired guest', async()=>{
 const worker=await makeWorker(),{db,sqlite}=createDB();
 const calls=[];
 let attempt=0;
 const env={DB:db,AGENT_TOKEN:'agent-secret',PC_API_VPC:{fetch:async(request)=>{
   const id=new URL(request.url).pathname.split('/')[3];
   calls.push(id);
   if(id==='pending' && attempt===0) return new Response(null,{status:409});
   if(id==='storage_error') return new Response(null,{status:503});
   return new Response(null,{status:200});
 }}};
 for(const [id,status,owner,workerId] of [['pending','deleting','firebase','agent-a'],['expired','deleting','public',null],['storage_error','deleting','firebase',null],['other_agent','deleting','firebase','agent-b'],['running','running','firebase','agent-a']]){
   sqlite.prepare("INSERT INTO jobs(id,status,owner_type,worker_id,public_expires_at) VALUES(?,?,?,?,datetime('now','-1 hour'))").run(id,status,owner,workerId);
 }
 const poll=(token='agent-secret')=>worker.fetch(req('/agent/reconcile-deletions',token,{worker_id:'agent-a'}),env,{});
 assert.equal((await poll('bad')).status,401);
 assert.deepEqual(calls,[]);
 const first=await poll();
 assert.equal(first.status,200);
 const state=id=>sqlite.prepare("SELECT status,deleted_at FROM jobs WHERE id=?").get(id);
 assert.equal(state('pending').status,'deleting');
 assert.equal(state('storage_error').status,'deleting');
 assert.equal(state('expired').status,'deleted');assert.ok(state('expired').deleted_at);
 assert.equal(state('other_agent').status,'deleting');
 assert.equal(state('running').status,'running');
 attempt++;
 assert.equal((await poll()).status,200);
 assert.equal(state('pending').status,'deleted');assert.ok(state('pending').deleted_at);
 assert.equal((await poll()).status,200);
 assert.equal(calls.filter(id=>id==='pending').length,2);
 assert.equal(calls.filter(id=>id==='expired').length,1);
 assert.ok(!calls.includes('other_agent')&&!calls.includes('running'));
 sqlite.close();
});

test('POST jobs never exposes a claimable partial upload and preserves deletion on upload failure', async()=>{
 const worker=await makeWorker(),{db,sqlite}=createDB(true);
 sqlite.prepare("INSERT INTO user_api_providers(id,user_id,display_name,provider_type,base_url,model,priority,enabled) VALUES('provider','mock-user-123','Synthetic','openai_compatible','https://synthetic.invalid/v1','test',1,1)").run();
 const observed=[];
 let mode='success', jobId;
 const env={DB:db,AUTH_MODE:'mock',FIREBASE_PROJECT_ID:'test-project',AGENT_TOKEN:'agent-secret',
  PC_API_VPC:{fetch:async(request)=>{
   const url=new URL(request.url);
   if(request.method==='PUT'){
    jobId=url.pathname.split('/')[3];
    observed.push(sqlite.prepare('SELECT status FROM jobs WHERE id=?').get(jobId).status);
    if(mode==='success'){
     const claim=await worker.fetch(req('/agent/claim','agent-secret',{worker_id:'agent-a'}),env,{});
     observed.push((await claim.json()).job);
     return new Response(null,{status:200});
    }
    if(mode==='disconnect') throw new Error('synthetic upstream disconnect');
    const deletion=await worker.fetch(new Request('https://pdftr.oligami.workers.dev/jobs/'+jobId,
     {method:'DELETE',headers:{Authorization:'Bearer mock-test'}}),env,{});
    assert.equal(deletion.status,202);
    return new Response(null,{status:409});
   }
   if(url.pathname.endsWith('/delete')) return new Response(null,{status:mode==='race'?409:200});
   return new Response(null,{status:200});
  }}};
 const post=()=>{
  const body=new FormData();body.set('pdf',new Blob(['%PDF-1.4\nsynthetic'],{type:'application/pdf'}),'synthetic.pdf');
  return worker.fetch(new Request('https://pdftr.oligami.workers.dev/jobs',{method:'POST',headers:{Authorization:'Bearer mock-test'},body}),env,{waitUntil(){}});
 };
 const success=await post();
 assert.equal(success.status,200,await success.clone().text());
 assert.deepEqual(observed,['uploading',null]);
 assert.equal(sqlite.prepare('SELECT status FROM jobs WHERE id=?').get(jobId).status,'queued');
 sqlite.prepare("UPDATE jobs SET status='completed' WHERE id=?").run(jobId);
 mode='race';
 const failed=await post();
 assert.equal(failed.status,502,await failed.clone().text());
 assert.equal(sqlite.prepare('SELECT status FROM jobs WHERE id=?').get(jobId).status,'deleting');
 mode='disconnect';
 const lost=await post();
 assert.equal(lost.status,502,await lost.clone().text());
 assert.equal(sqlite.prepare('SELECT status FROM jobs WHERE id=?').get(jobId).status,'deleted');
 assert.equal(sqlite.prepare('SELECT jobs_created FROM usage_limits').get().jobs_created,1);
 sqlite.close();
});

test('agent cleans abandoned uploading rows without claiming or deleting a fresh upload',async()=>{
 const worker=await makeWorker(),{db,sqlite}=createDB(true);
 const deleted=[];
 const env={DB:db,AGENT_TOKEN:'agent-secret',PC_API_VPC:{fetch:async(request)=>{
   deleted.push(new URL(request.url).pathname.split('/')[3]);
   return new Response(null,{status:200});
 }}};
 for(const [id,age] of [['abandoned','-3 hours'],['fresh','-1 minute']]){
  sqlite.prepare("INSERT INTO jobs(id,user_id,original_filename,status,created_at) VALUES(?,'synthetic','fake.pdf','uploading',datetime('now',?))").run(id,age);
 }
 const response=await worker.fetch(req('/agent/reconcile-deletions','agent-secret',{worker_id:'agent-a'}),env,{});
 assert.equal(response.status,200);
 assert.deepEqual(deleted,['abandoned']);
 assert.equal(sqlite.prepare("SELECT status FROM jobs WHERE id='abandoned'").get().status,'deleted');
 assert.equal(sqlite.prepare("SELECT status FROM jobs WHERE id='fresh'").get().status,'uploading');
 const claim=await worker.fetch(req('/agent/claim','agent-secret',{worker_id:'agent-a'}),env,{});
 assert.equal((await claim.json()).job,null);
 sqlite.close();
});

test('trusted agent defers transient Gemini provider outage with accurate waiting_provider state', async()=>{
 const worker=await makeWorker(),{db,sqlite}=createDB();
 const env={DB:db,AGENT_TOKEN:'agent-secret',CORS_ORIGIN:'https://pdftr.pages.dev'};
 sqlite.prepare("INSERT INTO jobs(id,status,original_filename,owner_type,progress_percent,worker_id,claimed_at,started_at) VALUES('provider_503','running','fake.pdf','firebase',0,'pc-agent','2026-12-10T11:00:02.000Z','2026-12-10T11:00:00.000Z')").run();
 const payload={reason:'provider_unavailable',retry_after_seconds:900,worker_id:'pc-agent',claimed_at:'2026-12-10T11:00:00.000Z'};
 const url='/agent/jobs/provider_503/defer';
 assert.equal((await worker.fetch(req(url,'wrong',payload),env,{})).status,401);
 const result=await worker.fetch(req(url,'agent-secret',payload),env,{});
 assert.equal(result.status,200,await result.text());
 const job=sqlite.prepare("SELECT status,progress_phase,progress_message,defer_count,deferred_until FROM jobs WHERE id='provider_503'").get();
 assert.equal(job.status,'queued');
 assert.equal(job.progress_phase,'waiting_provider');
 assert.match(job.progress_message,/Gemini|provider|capacity/i);
 assert.equal(job.defer_count,1);
 assert.ok(Date.parse(job.deferred_until)>Date.now()+800000);
 sqlite.prepare("UPDATE jobs SET deferred_until=datetime('now', '-1 minute') WHERE id='provider_503'").run();
 const response=await worker.fetch(req('/agent/claim','agent-secret',{worker_id:'pc-agent'}),env,{});
 assert.equal((await response.json()).job.id,'provider_503');
 const reclaimed=sqlite.prepare("SELECT status,progress_phase,progress_message,defer_count FROM jobs WHERE id='provider_503'").get();
 assert.equal(reclaimed.status,'running');
 assert.equal(reclaimed.progress_phase,'resuming');
 assert.match(reclaimed.progress_message,/Gemini|provider/i);
 assert.doesNotMatch(reclaimed.progress_message,/quota/i);
 assert.equal(reclaimed.defer_count,1);
 sqlite.close();
});
