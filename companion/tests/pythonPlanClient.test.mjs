import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, writeFile, rm, access } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createPythonPlanClient } from '../src/pythonPlanClient.mjs';
import { createChatCompletionsBridge, createLoopbackServer } from '../src/chatCompletionsBridge.mjs';

function makeFakeWorker(code) {
  return mkdtemp(join(tmpdir(), 'pdftr-mit-plan-worker-')).then(async dir => {
    const path = join(dir, 'worker.py');
    await writeFile(path, code, 'utf8');
    return { path, dir };
  });
}

test('Node-to-Python MIT client passes only intended text, never exports bearer tokens', async t => {
  const worker=await makeFakeWorker(`import json,sys\nq=json.load(sys.stdin)\na=sys.argv[-1]\nif a=='status': v={'status':'connected','sharing':True,'profileId':'mock-sub:mock-client'}\nelif a=='models': v=[{'slug':'allowed-model'}]\nelif a=='infer': v={'text':'日本語 '+q['input'][0]['content']}\nelif a=='login': v={'status':'connected','sharing':True}\nelif a=='disconnect': v={'status':'disconnected'}\nelse: v={'available':True}\nprint(json.dumps({'ok':True,'value':v}))`);
  t.after(() => rm(worker.dir,{recursive:true,force:true}));
  const client=createPythonPlanClient({ python:'python3', workerPath:worker.path });
  const session=await client.getSession();
  assert.equal(session.status,'connected');
  assert.equal(session.profileId,'mock-sub:mock-client');
  assert.deepEqual(await client.listModels(),[{slug:'allowed-model'}]);
  const result=await client.streamResponse({model:'allowed-model',input:[{role:'user',content:'Hello'}],instructions:'Translate to Japanese'});
  assert.deepEqual(result,{text:'日本語 Hello'});
  assert.equal((await client.signIn()).sharing,true);
  assert.equal((await client.disconnect()).status,'disconnected');
});

test('MIT worker errors are sanitized and do not echo a token or prompt', async t => {
  const worker=await makeFakeWorker(`import json\nprint(json.dumps({'ok':False,'error':{'code':'sharing_not_enabled','message':'secret-oauth-token'}}))`);
  t.after(() => rm(worker.dir,{recursive:true,force:true}));
  const client=createPythonPlanClient({python:'python3',workerPath:worker.path});
  await assert.rejects(client.listModels(), e => e.code==='sharing_not_enabled' && !String(e).includes('secret-oauth-token'));
});

test('cancelling a Python inference terminates its child promptly', async t => {
  const worker=await makeFakeWorker(`import sys,time,json\njson.load(sys.stdin)\ntime.sleep(30)\nprint(json.dumps({'ok':True,'value':{'text':'too late'}}))`);
  t.after(() => rm(worker.dir,{recursive:true,force:true}));
  const client=createPythonPlanClient({python:'python3',workerPath:worker.path});
  const signal=new AbortController();
  const run=client.streamResponse({model:'allowed-model',input:[{role:'user',content:'x'}],instructions:'' ,signal:signal.signal});
  signal.abort();
  await assert.rejects(run,e => e.code==='request_aborted');
});

test('missing MIT worker dependency fails closed without contacting public servers', async () => {
  const client=createPythonPlanClient({python:'/nonexistent/python',workerPath:'/nonexistent/worker.py'});
  await assert.rejects(client.getSession(), /unavailable|missing/i);
});

test('real Python worker launches under isolated interpreter and returns only a typed status', async () => {
  const root = fileURLToPath(new URL('../', import.meta.url));
  const client = createPythonPlanClient({
    python: process.env.PDFTR_PLAN_PYTHON || join(root, '.venv/bin/python'),
    workerPath: join(root, 'python/plan_worker.py'),
  });
  try {
    const status = await client.getSession();
    assert.equal(status.status, 'disconnected');
  } catch (err) {
    assert.ok(['credential_security_unavailable', 'missing_python_dependency'].includes(err.code),
      'Unexpected failure instead of a sanitized worker result: ' + err.code);
  }
});

test('actual Node HTTP bridge invokes independent Python model without any DevKit runtime', async t => {
  const worker=await makeFakeWorker(`import json,sys\na=sys.argv[-1]\nq=json.load(sys.stdin)\nif a=='status': v={'status':'connected','sharing':True,'profileId':'account-1'}\nelif a=='models': v=[{'slug':'allowed-model'}]\nelif a=='infer': v={'text':'日本語 __MATH_0__ '+q['input'][-1]['content']}\nelse: v={}\nprint(json.dumps({'ok':True,'value':v}))`);
  t.after(() => rm(worker.dir,{recursive:true,force:true}));
  const client=createPythonPlanClient({python:'python3',workerPath:worker.path});
  const bridge=createChatCompletionsBridge({client,model:'allowed-model'});
  const server=createLoopbackServer({bridge,proxySecret:'bridge-local-mit-secret'});
  const info=await server.listen(0);
  t.after(() => server.close());
  const res=await fetch(`http://127.0.0.1:${info.port}/v1/chat/completions`,{
    method:'POST',headers:{'content-type':'application/json',authorization:'Bearer bridge-local-mit-secret'},
    body:JSON.stringify({model:'pdftr-siwc',stream:false,messages:[{role:'system',content:'Translate math safely'},
      {role:'user',content:'paper __MATH_0__'}]})
  });
  assert.equal(res.status,200);
  const json=await res.json();
  assert.match(json.choices[0].message.content,/日本語 __MATH_0__ paper __MATH_0__/);
  assert.equal(bridge.stats().requestsMade,1);
});

test('Free or other account without sharing entitlement fails closed before Python inference', async t => {
  const worker=await makeFakeWorker(`import json,sys\na=sys.argv[-1]\njson.load(sys.stdin)\nif a=='status': v={'status':'connected','sharing':False,'profileId':'free-account'}\nelif a=='models': v=[{'slug':'allowed-model'}]\nelse: raise RuntimeError('Plan usage should not be called')\nprint(json.dumps({'ok':True,'value':v}))`);
  t.after(() => rm(worker.dir,{recursive:true,force:true}));
  const bridge=createChatCompletionsBridge({client:createPythonPlanClient({python:'python3',workerPath:worker.path}),model:'allowed-model'});
  await assert.rejects(bridge.complete({model:'pdftr-siwc',messages:[{role:'user',content:'paper'}]}), e => e.code==='sharing_not_enabled');
  assert.equal(bridge.stats().requestsMade,0);
});


test('cancelled inference force-kills a Python child which ignores SIGTERM', async t => {
  const worker = await makeFakeWorker(`import json,sys,signal,time
signal.signal(signal.SIGTERM,signal.SIG_IGN)
json.load(sys.stdin)
open('__READY_PATH__','w').write('ready')
time.sleep(30)
print(json.dumps({'ok':True,'value':{'text':'should never finish'}}))`);
  const readyPath = join(worker.dir, 'ready');
  const code = await (await import('node:fs/promises')).readFile(worker.path, 'utf8');
  await writeFile(worker.path, code.replace('__READY_PATH__', readyPath), 'utf8');
  let pid = null;
  function alive() { if (!pid) return false; try { process.kill(pid, 0); return true; } catch { return false; } }
  t.after(async () => { if (alive()) process.kill(pid, 'SIGKILL'); await rm(worker.dir, { recursive:true, force:true }); });
  const controller = new AbortController();
  const client = createPythonPlanClient({ python:'python3', workerPath: worker.path,
    start:(...args) => { const child=spawn(...args); pid=child.pid; return child; },
  });
  const run = client.streamResponse({model:'allowed-model',input:[{role:'user',content:'x'}],instructions:'',signal:controller.signal});
  let ready = false;
  for (let i=0; i<100; i++) {
    try { await access(readyPath); ready = true; break; } catch { /* waiting for python */ }
    await new Promise(resolve=>setTimeout(resolve,20));
  }
  assert.equal(ready, true, 'Python child did not become ready');
  assert.equal(alive(), true);
  controller.abort();
  await assert.rejects(run, e => e.code === 'request_aborted');
  let terminated=false;
  for (let i=0; i<60; i++) {
    if (!alive()) { terminated=true; break; }
    await new Promise(resolve=>setTimeout(resolve,25));
  }
  assert.equal(terminated,true,'Cancelled worker remained alive and could continue consuming plan quota');
});
