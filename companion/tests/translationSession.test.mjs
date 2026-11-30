import test from 'node:test';
import assert from 'node:assert/strict';
import { planGroups, translateParagraphs, DEFAULT_LIMITS } from '../src/translationSession.mjs';

const paragraphs = (values) => values.map((text, i) => ({ id: 'p' + i, text }));
const options = (rest = {}) => ({
  client: makeClient(),
  accountNamespace: 'test-profile-a',
  model: 'test-model',
  paragraphs: paragraphs(['alpha __MATH_0__', 'beta']),
  ...rest,
});
function makeClient(override, { sharing = true, models = [{ slug: 'test-model' }] } = {}) {
  const client = {
    calls: [],
    async getSession() { return { sharing }; },
    async listModels() { return models; },
    async streamResponse(req) {
      client.calls.push(req);
      if (override) return override(req);
      const value = JSON.parse(req.input);
      return { text: JSON.stringify({ paragraphs: value.paragraphs.map(p => ({ id: p.id, text: 'JA:' + p.text })) }) };
    },
  };
  return client;
}

test('groups preserve order and paragraph boundaries within conservative limits', () => {
  const groups = planGroups(paragraphs(['abc', 'def', 'ghi']), {
    maxRequestsPerJob: 3, maxSourceCharsPerJob: 100,
    maxGroupChars: 6, maxParagraphsPerGroup: 2,
  });
  assert.deepEqual(groups.map(g => g.map(p => p.id)), [['p0', 'p1'], ['p2']]);
  assert.deepEqual(groups.flat().map(p => p.text), ['abc', 'def', 'ghi']);
});

test('oversized jobs and duplicated IDs fail preflight before AI requests', async () => {
  const client = makeClient();
  await assert.rejects(
    translateParagraphs(options({
      client, paragraphs: paragraphs(['abc', 'def', 'ghi']),
      limits: { maxRequestsPerJob: 1, maxSourceCharsPerJob: 100,
        maxGroupChars: 3, maxParagraphsPerGroup: 1 },
    })), /request limit/i
  );
  assert.equal(client.calls.length, 0);
  assert.throws(() => planGroups([{ id: 'x', text: 'A' }, { id: 'x', text: 'B' }]), /duplicate/i);
  assert.throws(() => planGroups(paragraphs(['012345']), {
    ...DEFAULT_LIMITS, maxSourceCharsPerJob: 5,
  }), /source character limit/i);
});

test('subscription consent must be granted and a cache namespace supplied', async () => {
  const denied = makeClient(null, { sharing: false });
  await assert.rejects(translateParagraphs(options({ client: denied })), /permission/i);
  assert.equal(denied.calls.length, 0);
  await assert.rejects(translateParagraphs(options({ accountNamespace: '' })), /namespace/i);
});

test('chosen model must appear in signed-in account model list', async () => {
  const client = makeClient(null, { models: [{ slug: 'other-model' }] });
  await assert.rejects(translateParagraphs(options({ client })), /not available/i);
  assert.equal(client.calls.length, 0);
});

test('successful translation maps IDs, keeps placeholders and uses stable instructions', async () => {
  const client = makeClient();
  const result = await translateParagraphs(options({ client }));
  assert.deepEqual(result.paragraphs, [
    { id: 'p0', text: 'JA:alpha __MATH_0__' },
    { id: 'p1', text: 'JA:beta' },
  ]);
  assert.equal(result.requestsMade, 1);
  assert.equal(result.cacheHits, 0);
  assert.equal(client.calls[0].model, 'test-model');
  assert.match(client.calls[0].instructions, /Japanese/i);
  assert.doesNotMatch(JSON.stringify(client.calls[0]), /access_token|refresh_token/);
});

test('never retries a failed request and does not cache an incomplete answer', async () => {
  let calls = 0;
  const client = makeClient(() => { calls++; throw new Error('subscription_sharing_usage_limit_exceeded'); });
  const cache = new Map();
  await assert.rejects(translateParagraphs(options({ client, cache })), /usage_limit/);
  assert.equal(calls, 1);
  assert.equal(cache.size, 0);
});

test('malformed output, wrong IDs and lost math placeholders fail closed', async () => {
  for (const value of [
    'not json',
    JSON.stringify({ paragraphs: [{ id: 'wrong', text: 'x' }, { id: 'p1', text: 'y' }] }),
    JSON.stringify({ paragraphs: [{ id: 'p0', text: 'lost placeholder' }, { id: 'p1', text: 'y' }] }),
    JSON.stringify({ paragraphs: [{ id: 'p0', text: '' }, { id: 'p1', text: 'y' }] }),
  ]) {
    const cache = new Map();
    const client = makeClient(() => ({ text: value }));
    await assert.rejects(translateParagraphs(options({ client, cache })));
    assert.equal(cache.size, 0);
    assert.equal(client.calls.length, 1);
  }
});

test('identical completed requests reuse local cache, but accounts and glossary do not mix', async () => {
  const client = makeClient();
  const cache = new Map();
  const a = options({ client, cache, glossaryVersion: 'g1' });
  await translateParagraphs(a);
  const again = await translateParagraphs(a);
  assert.equal(again.requestsMade, 0);
  assert.equal(again.cacheHits, 1);
  assert.equal(client.calls.length, 1);
  await translateParagraphs({ ...a, accountNamespace: 'test-profile-b' });
  await translateParagraphs({ ...a, glossaryVersion: 'g2' });
  assert.equal(client.calls.length, 3);
});

test('multiple requests are sequential, with no hidden parallel usage', async () => {
  let active = 0, peak = 0;
  const client = makeClient(async req => {
    active++; peak = Math.max(peak, active);
    await new Promise(resolve => setTimeout(resolve, 2));
    active--;
    return { text: JSON.stringify({ paragraphs: JSON.parse(req.input).paragraphs.map(p => ({
      id: p.id, text: 'JA:' + p.text,
    })) }) };
  });
  const result = await translateParagraphs(options({
    client, paragraphs: paragraphs(['a', 'b', 'c']),
    limits: { ...DEFAULT_LIMITS, maxGroupChars: 1, maxParagraphsPerGroup: 1 },
  }));
  assert.equal(result.requestsMade, 3);
  assert.equal(peak, 1);
});
