const test = require('node:test');
const assert = require('node:assert/strict');
const {DatabaseSync} = require('node:sqlite');
const {build} = require('esbuild');
const path = require('node:path');
const {pathToFileURL} = require('node:url');

const root = path.resolve(__dirname, '..');
async function makeWorker() {
  const outfile = path.join(root, '.tmp', 'job-progress-integration-worker.mjs');
  await build({entryPoints:[path.join(root, 'src', 'index.ts')], outfile,
    platform:'browser', format:'esm', bundle:true, logLevel:'silent', target:'es2022'});
  return (await import(pathToFileURL(outfile).href + '?test=' + Date.now())).default;
}
function fakeDB() {
  const sqlite = new DatabaseSync(':memory:');
  sqlite.exec(`CREATE TABLE jobs (
    id TEXT PRIMARY KEY, status TEXT, progress_percent INTEGER, progress_phase TEXT,
    progress_message TEXT, error_message TEXT, log_tail TEXT, execution_metadata TEXT,
    active_provider_name TEXT, claimed_at TEXT, finished_at TEXT, download_expires_at TEXT,
    retention_exempt INTEGER DEFAULT 0
  )`);
  const db = {
    prepare(sql) {
      const bind = (...args) => ({
        async first(){ return sqlite.prepare(sql).get(...args) ?? null; },
        async run(){ return {meta:{changes:sqlite.prepare(sql).run(...args).changes}}; }
      });
      return {bind, ...bind()};
    }
  };
  return {sqlite, db};
}
function body(epoch,attempt,percent) {
  return {progress_percent:percent, progress_phase:'processing', status:'running',
    progress_message:'Translating', active_provider_name:attempt===2?'SiliconFlow Free':'Gemini Gateway',
    execution_metadata:{provider:'synthetic', engine:'OpenAICompatible',
      route:'router', router_used:true, attempt_epoch:epoch, attempt_number:attempt}};
}
function req(payload) {
  return new Request('https://pdftr.example/agent/jobs/synthetic_job/progress',{
    method:'POST',headers:{Authorization:'Bearer test-token','Content-Type':'application/json'},
    body:JSON.stringify(payload)
  });
}

test('running progress resets only on a newer attempt, never on older or same attempt', async()=>{
  const app = await makeWorker();
  const {sqlite, db} = fakeDB();
  const env={DB:db, AGENT_TOKEN:'test-token'};
  sqlite.prepare("INSERT INTO jobs(id,status,progress_percent) VALUES ('synthetic_job','running',0)").run();
  async function send(payload) {
    const response=await app.fetch(req(payload),env,{});
    assert.equal(response.status,200,await response.text());
  }
  function latest(){
    const x=sqlite.prepare("SELECT progress_percent,execution_metadata,active_provider_name FROM jobs WHERE id='synthetic_job'").get();
    return {...x, meta:JSON.parse(x.execution_metadata)};
  }
  await send(body(1001,1,99));
  assert.equal(latest().progress_percent,99);
  await send(body(1002,2,20));
  assert.equal(latest().progress_percent,20, 'new attempt must start at its own 20%');
  assert.equal(latest().meta.attempt_number,2);
  await send(body(1001,1,100));
  assert.equal(latest().progress_percent,20, 'late old attempt event must not be applied');
  assert.equal(latest().active_provider_name,'SiliconFlow Free');
  await send(body(1002,2,10));
  assert.equal(latest().progress_percent,20,'same attempt is monotonic');
  await send(body(1002,2,65));
  assert.equal(latest().progress_percent,65);
  await send(body(1002,2,100));
  assert.equal(latest().progress_percent,99,
    'running jobs must not show 100% before validating final PDFs');
  const complete=await app.fetch(new Request('https://pdftr.example/agent/jobs/synthetic_job/succeeded',{
    method:'POST',headers:{Authorization:'Bearer test-token','Content-Type':'application/json'},
    body:JSON.stringify({execution_metadata:body(1002,2,100).execution_metadata})
  }),env,{});
  assert.equal(complete.status,200);
  const completed=sqlite.prepare("SELECT progress_percent,status FROM jobs WHERE id='synthetic_job'").get();
  assert.equal(completed.progress_percent,100);
  assert.equal(completed.status,'completed');
  sqlite.close();
});


test('failed terminal response retains actionable reason and last attempt metadata',async()=>{
  const app=await makeWorker(), {sqlite, db}=fakeDB();
  const env={DB:db, AGENT_TOKEN:'test-token'};
  sqlite.prepare("INSERT INTO jobs(id,status,progress_percent) VALUES('synthetic_job','running',0)").run();
  const progress=await app.fetch(req(body(2002,2,79)),env,{});
  assert.equal(progress.status,200);
  const reason='Native provider stalled: no progress for 240s; translation child stopped';
  const response=await app.fetch(new Request('https://pdftr.example/agent/jobs/synthetic_job/failed',{
    method:'POST', headers:{Authorization:'Bearer test-token','Content-Type':'application/json'},
    body:JSON.stringify({error_message:reason,execution_metadata:body(2002,2,79).execution_metadata})
  }),env,{});
  assert.equal(response.status,200);
  const row=sqlite.prepare("SELECT status,error_message,execution_metadata FROM jobs WHERE id='synthetic_job'").get();
  assert.equal(row.status,'failed');
  assert.equal(row.error_message,reason);
  assert.equal(JSON.parse(row.execution_metadata).attempt_number,2);
  sqlite.close();
});


test('progress updates never commit completed PDFs; only succeeded endpoint finalizes',async()=>{
  const app=await makeWorker(), {sqlite,db}=fakeDB();
  const env={DB:db,AGENT_TOKEN:'test-token'};
  sqlite.prepare("INSERT INTO jobs(id,status,progress_percent) VALUES('synthetic_job','running',99)").run();
  const progress={...body(3001,1,100), status:'completed'};
  const response=await app.fetch(req(progress),env,{});
  assert.equal(response.status,400, 'a progress notice cannot publish an unvalidated PDF');
  assert.equal(sqlite.prepare("SELECT status,progress_percent FROM jobs WHERE id='synthetic_job'").get().status,'running');
  const finalize=await app.fetch(new Request('https://pdftr.example/agent/jobs/synthetic_job/succeeded',{
    method:'POST',headers:{Authorization:'Bearer test-token','Content-Type':'application/json'},
    body:JSON.stringify({execution_metadata:body(3001,1,100).execution_metadata})
  }),env,{});
  assert.equal(finalize.status,200);
  const final=sqlite.prepare("SELECT status,progress_percent FROM jobs WHERE id='synthetic_job'").get();
  assert.equal(final.status,'completed');
  assert.equal(final.progress_percent,100);
  sqlite.close();
});
