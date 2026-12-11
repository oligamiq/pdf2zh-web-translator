import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const mainWorkflow = readFileSync(new URL('../../.github/workflows/main-pipeline.yml', import.meta.url), 'utf8');
const backendWorkflow = readFileSync(new URL('../../.github/workflows/deploy-backend.yml', import.meta.url), 'utf8');

function mainJobIds(source) {
  const [, jobs] = source.split(/\njobs:\s*\n/);
  assert.ok(jobs, 'main pipeline must declare jobs');
  return [...jobs.matchAll(/^  ([a-z][a-z0-9-]*):\s*$/gm)].map((match) => match[1]);
}

test('push-to-main is build and test only; production is host-managed', () => {
  assert.deepEqual(mainJobIds(mainWorkflow), ['test', 'backend-image', 'release-policy']);
  assert.doesNotMatch(mainWorkflow, /uses:\s*\.\/\.github\/workflows\/deploy-(worker|backend|frontend)\.yml/);
  assert.doesNotMatch(mainWorkflow, /uses:\s*\.\/\.github\/workflows\/prod-smoke\.yml/);
  assert.doesNotMatch(mainWorkflow, /\bcrane\s+tag\b/);
  assert.doesNotMatch(mainWorkflow, /docker-compose\.autodeploy\.yml/, 'inactive Watchtower template must not be validated as the production deploy config');
  assert.doesNotMatch(mainWorkflow, /com\.centurylinklabs\.watchtower\.enable/, 'no false proof that Watchtower is enabled on the live host');
});

test('pipeline declares non-deployment explicitly in GitHub step summary', () => {
  assert.match(mainWorkflow, /release-policy:/);
  assert.match(mainWorkflow, /host-managed/);
  assert.match(mainWorkflow, /GITHUB_STEP_SUMMARY/);
  assert.match(mainWorkflow, /NOT deployed/);
});

test('legacy backend deployment entrypoint refuses unsafe Watchtower rollout before any tag', () => {
  const guard = backendWorkflow.indexOf('Refuse unsupported Watchtower rollout');
  const promote = backendWorkflow.indexOf('Tag candidate as production');
  assert.ok(guard > -1, 'expected fail-closed legacy deployment guard');
  assert.ok(promote === -1 || guard < promote, 'guard must execute before promotion');
  assert.match(backendWorkflow, /exit 1/);
});
