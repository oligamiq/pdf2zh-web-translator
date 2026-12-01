import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, readFile, stat, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { parseCliArguments, createProxySecretFile, runCli } from '../src/cli.mjs';

test('help and status are distinct; serving requires explicit model choice', () => {
  assert.deepEqual(parseCliArguments(['help']), { command: 'help' });
  assert.deepEqual(parseCliArguments(['serve', '--model', 'gpt-test', '--port', '18789']),
    { command: 'serve', model: 'gpt-test', port: 18789, maxRequests: 8 });
  assert.throws(() => parseCliArguments(['serve']), /model/i);
  assert.throws(() => parseCliArguments(['serve', '--model', 'x', '--port', 'abc']), /port/i);
  assert.throws(() => parseCliArguments(['serve', '--model', 'x', '--max-requests', '0']), /requests/i);
  assert.throws(() => parseCliArguments(['serve', '--model', 'x', '--unknown']), /unknown/i);
});

test('proxy secret is generated under owner-only directory with restrictive file mode', async (t) => {
  const base = await mkdtemp(join(tmpdir(), 'pdftr-cli-test-'));
  t.after(async () => rm(base, { recursive: true, force: true }));
  const { directory, secretPath, secret } = await createProxySecretFile({ parentDir: base });
  t.after(async () => rm(directory, { recursive: true, force: true }));
  const file = await stat(secretPath);
  const folder = await stat(directory);
  assert.equal(file.mode & 0o777, 0o600);
  assert.equal(folder.mode & 0o777, 0o700);
  assert.equal((await readFile(secretPath, 'utf8')).trim(), secret);
  assert.ok(secret.length >= 32);
  assert.ok(!secret.includes('\n'));
});

test('help prints documentation without importing SDK or reading keyring', () => {
  const cli = fileURLToPath(new URL('../src/cli.mjs', import.meta.url));
  const output = spawnSync(process.execPath, [cli, 'help'], {
    encoding: 'utf8', timeout: 8000, env: { PATH: '/usr/bin:/bin', HOME: '/nonexistent' },
  });
  assert.equal(output.status, 0, output.stderr);
  assert.match(output.stdout, /init-key/);
  assert.match(output.stdout, /serve --model/);
  assert.doesNotMatch(output.stdout, /Bearer|access_token|refresh_token/);
});


test('connected account without plan-sharing scope gets a clear non-inference message', async () => {
  let modelsQueried = false;
  const client = {
    getSession: async () => ({ status:'connected', sharing:false, profileLabel:null }),
    listModels: async () => { modelsQueried = true; return []; },
  };
  const logs = [];
  const io = { log: value => logs.push(value) };
  await runCli(['status'], io, {clientFactory: () => client});
  assert.match(logs.join(''), /"status": "connected"/);
  assert.match(logs.join(''), /"sharing": false/);
  await assert.rejects(runCli(['models'], io, {clientFactory: () => client}),
    /connected.+not (authorized|granted|eligible|enabled)|permission.+unavailable/i);
  assert.equal(modelsQueried, false);
});
