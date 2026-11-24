import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { transformSync } from 'esbuild';
const source = readFileSync(new URL('../src/jobLifecycle.ts', import.meta.url), 'utf8');
const {code} = transformSync(source, {loader:'ts', format:'esm'});
const {jobStatusLabel, deletionConfirmed} = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));

test('transient uploading and deleting statuses are not displayed as failure', () => {
  assert.equal(jobStatusLabel('uploading'), 'アップロード中');
  assert.equal(jobStatusLabel('deleting'), '削除処理中');
  assert.equal(jobStatusLabel('queued'), '待機中');
  assert.equal(jobStatusLabel('running'), '変換中');
  assert.equal(jobStatusLabel('completed'), '完了');
  assert.equal(jobStatusLabel('succeeded'), '完了');
  assert.equal(jobStatusLabel('failed'), '失敗');
});
test('a pending delete does not remove the guest receipt', () => {
  assert.equal(deletionConfirmed(202, {status:'deleting'}), false);
  assert.equal(deletionConfirmed(200, {success:true}), true);
  assert.equal(deletionConfirmed(200, {status:'deleting'}), false);
});
