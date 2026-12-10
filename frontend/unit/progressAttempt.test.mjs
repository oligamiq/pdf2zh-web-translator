import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { transformSync } from 'esbuild';

const source=readFileSync(new URL('../src/progressAttempt.ts',import.meta.url),'utf8');
const {code}=transformSync(source,{loader:'ts',format:'esm'});
const {jobAttemptNumber}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));

test('parses a current attempt from trusted sanitized job metadata',()=>{
  assert.equal(jobAttemptNumber('{"attempt_number":2,"attempt_epoch":123}'),2);
  assert.equal(jobAttemptNumber({attempt_number:3,attempt_epoch:456}),3);
});
test('invalid and older jobs do not invent attempt counts',()=>{
  assert.equal(jobAttemptNumber(null),null);
  assert.equal(jobAttemptNumber('{broken json'),null);
  assert.equal(jobAttemptNumber('{"attempt_number":-1}'),null);
  assert.equal(jobAttemptNumber('{"attempt_number":"3"}'),null);
});
