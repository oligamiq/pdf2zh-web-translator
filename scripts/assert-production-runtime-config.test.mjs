import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';

const checker = resolve(import.meta.dirname, 'assert-production-runtime-config.mjs');
const apiBase = 'https://pdftr.oligami.workers.dev';
const fakePublicSiteKey = '0x4' + 'A'.repeat(21);
const fakeTestSiteKey = '1x00000000000000000000AA';

function runChecker(js) {
  const dir = mkdtempSync(join(tmpdir(), 'pdftr-turnstile-contract-'));
  try {
    const dist = join(dir, 'frontend', 'dist');
    mkdirSync(dist, { recursive: true });
    writeFileSync(join(dist, 'index.html'), '<html><body>PDFTR</body></html>');
    writeFileSync(join(dist, 'client.js'), `const api = ${JSON.stringify(apiBase)};\n${js}`);
    return spawnSync(process.execPath, [checker], {cwd: dir, encoding: 'utf8'});
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

test('rejects a production bundle whose Turnstile site key was omitted', () => {
  const result = runChecker('function upload(){throw new Error("Turnstile configuration is missing.")}');
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /Turnstile/i);
});

test('accepts a production bundle with a real-format Turnstile site key', () => {
  const result = runChecker(`const turnstileSiteKey = ${JSON.stringify(fakePublicSiteKey)};`);
  assert.equal(result.status, 0, result.stderr);
});

test('rejects the Cloudflare testing-only Turnstile key', () => {
  const result = runChecker(`const turnstileSiteKey = ${JSON.stringify(fakeTestSiteKey)};`);
  assert.notEqual(result.status, 0);
});

test('rejects a Turnstile configuration-missing branch even if unrelated JS has a key', () => {
  const result = runChecker(`const unrelatedKey = ${JSON.stringify(fakePublicSiteKey)}; function upload(){throw new Error("Turnstile configuration is missing.")}`);
  assert.notEqual(result.status, 0);
});
