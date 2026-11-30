import test from 'node:test';
import assert from 'node:assert/strict';
import { createChatCompletionsBridge, createLoopbackServer } from '../src/chatCompletionsBridge.mjs';

const request = (content = 'Translate this mathematical paragraph __MATH_0__.', more = {}) => ({
  model: 'pdftr-siwc',
  messages: [{ role: 'system', content: 'Translate English into Japanese; preserve math.' },
    { role: 'user', content }],
  ...more,
});

function fakeClient(handler) {
  const calls = [];
  const client = {
    calls, session: { status: 'connected', sharing: true, profileId: 'profile-a' },
    models: [{ slug: 'actual-model', displayName: 'Actual model' }],
    async getSession() { return this.session; },
    async listModels() { return this.models; },
    async streamResponse(opts) {
      calls.push(opts);
      return handler ? await handler(opts) : { text: '日本語 __MATH_0__。' };
    },
  };
  return client;
}
function bridge(client = fakeClient(), limits = {}) {
  return createChatCompletionsBridge({
    client, model: 'actual-model', alias: 'pdftr-siwc',
    limits: { maxRequests: 8, maxInputCharsPerRequest: 4000, maxTotalInputChars: 30000, ...limits },
  });
}

test('translates Chat Completions messages with official Responses SDK interface', async () => {
  const client = fakeClient();
  const result = await bridge(client).complete(request());
  assert.equal(result.model, 'pdftr-siwc');
  assert.equal(result.choices[0].message.content, '日本語 __MATH_0__。');
  assert.equal(result.choices[0].finish_reason, 'stop');
  assert.deepEqual(result.usage, undefined);
  assert.equal(client.calls.length, 1);
  assert.equal(client.calls[0].model, 'actual-model');
  assert.match(client.calls[0].instructions, /Translate English into Japanese/);
  assert.deepEqual(client.calls[0].input, [{ role: 'user', content: request().messages[1].content }]);
  assert.doesNotMatch(JSON.stringify(client.calls[0]), /Bearer|accessToken|refreshToken/);
});

test('rejects unapproved consent, disconnected account or absent model before inference', async () => {
  const client = fakeClient();
  const handler = bridge(client);
  client.session = { status: 'connected', sharing: false, profileId: 'profile-a' };
  await assert.rejects(handler.complete(request()), /sharing|permission|consent/i);
  client.session = { status: 'disconnected', sharing: true, profileId: 'profile-a' };
  await assert.rejects(handler.complete(request()), /connected|sign.in/i);
  client.session = { status: 'connected', sharing: true, profileId: 'profile-a' };
  client.models = [{ slug: 'different-model' }];
  await assert.rejects(handler.complete(request()), /available|catalog/i);
  assert.equal(client.calls.length, 0);
});

test('rejects nontext prompts, unsupported tools, model substitution and long input', async () => {
  const client = fakeClient();
  const handler = bridge(client, { maxInputCharsPerRequest: 50 });
  for (const payload of [
    { ...request(), messages: [{ role: 'user', content: [{ type: 'image_url', image_url: 'https://example.org' }] }] },
    { ...request(), tools: [{ type: 'function', function: { name: 'x' } }] },
    { ...request(), model: 'another-model' },
    request('x'.repeat(80)),
  ]) await assert.rejects(handler.complete(payload));
  assert.equal(client.calls.length, 0);
});

test('caches completed identical requests for one account and never across profile changes', async () => {
  const client = fakeClient();
  const handler = bridge(client);
  await handler.complete(request());
  await handler.complete(request());
  assert.equal(client.calls.length, 1);
  assert.equal(handler.stats().cacheHits, 1);
  client.session = { status: 'connected', sharing: true, profileId: 'profile-b' };
  await handler.complete(request());
  assert.equal(client.calls.length, 2);
});

test('duplicate in-flight calls coalesce and distinct calls are sequential', async () => {
  let active = 0, peak = 0;
  const client = fakeClient(async () => {
    active++; peak = Math.max(peak, active);
    await new Promise(resolve => setTimeout(resolve, 8));
    active--;
    return { text: '日本語 __MATH_0__。' };
  });
  const handler = bridge(client);
  const [a, b, c] = await Promise.all([
    handler.complete(request()),
    handler.complete(request()),
    handler.complete(request('Different __MATH_0__')),
  ]);
  assert.equal(a.choices[0].message.content, b.choices[0].message.content);
  assert.equal(c.choices[0].message.content, '日本語 __MATH_0__。');
  assert.equal(client.calls.length, 2);
  assert.equal(peak, 1);
});

test('hard request cap and total input char cap prevent unexpected plan consumption', async () => {
  const client = fakeClient();
  const handler = bridge(client, { maxRequests: 1 });
  await handler.complete(request());
  await assert.rejects(handler.complete(request('second')), /request limit/i);
  assert.equal(client.calls.length, 1);
  const other = bridge(client, { maxTotalInputChars: 30 });
  await assert.rejects(other.complete(request()), /input.*limit/i);
  assert.equal(client.calls.length, 1);
});

test('failed or incomplete model responses are never cached or automatically retried', async () => {
  let calls = 0;
  const client = fakeClient(async () => {
    calls++; throw Object.assign(new Error('usage exhausted'), { code: 'subscription_sharing_usage_limit_exceeded' });
  });
  const handler = bridge(client);
  await assert.rejects(handler.complete(request()), /usage exhausted/);
  await assert.rejects(handler.complete(request('other')), /paused|usage limit/i);
  assert.equal(calls, 1);
  const invalid = fakeClient(async () => ({ text: '' }));
  await assert.rejects(bridge(invalid).complete(request()), /empty|incomplete/i);
  assert.equal(invalid.calls.length, 1);
});

test('local server serves only bearer-authenticated loopback JSON requests', async (t) => {
  const client = fakeClient();
  const server = createLoopbackServer({ bridge: bridge(client), proxySecret: 'very-local-secret' });
  const info = await server.listen(0);
  t.after(() => server.close());
  assert.equal(info.host, '127.0.0.1');
  const base = 'http://127.0.0.1:' + info.port;
  const opts = { method: 'POST', headers: { authorization: 'Bearer very-local-secret',
    'content-type': 'application/json' }, body: JSON.stringify(request()) };
  const wrong = await fetch(base + '/v1/chat/completions', { ...opts, headers: { 'content-type': 'application/json' } });
  assert.equal(wrong.status, 401);
  const denied = await fetch(base + '/v1/chat/completions', { ...opts, headers: { ...opts.headers, origin: 'https://evil.test' } });
  assert.equal(denied.status, 403);
  const ok = await fetch(base + '/v1/chat/completions', opts);
  assert.equal(ok.status, 200);
  const result = await ok.json();
  assert.equal(result.choices[0].message.content, '日本語 __MATH_0__。');
  assert.equal(ok.headers.get('access-control-allow-origin'), null);
});

test('streaming Chat Completions protocol sends result only after SDK completion', async (t) => {
  const client = fakeClient();
  const server = createLoopbackServer({ bridge: bridge(client), proxySecret: 'local-secret' });
  const info = await server.listen(0);
  t.after(() => server.close());
  const res = await fetch('http://127.0.0.1:' + info.port + '/v1/chat/completions', {
    method: 'POST',
    headers: { authorization: 'Bearer local-secret', 'content-type': 'application/json' },
    body: JSON.stringify(request('abc', { stream: true })),
  });
  assert.equal(res.status, 200);
  assert.match(res.headers.get('content-type'), /text\/event-stream/);
  const sse = await res.text();
  assert.match(sse, /chat\.completion\.chunk/);
  assert.match(sse, /日本語 __MATH_0__/);
  assert.match(sse, /data: \[DONE\]/);
});

test('switching accounts while queued aborts before sending the next inference', async () => {
  let release;
  const hold = new Promise(resolve => { release = resolve; });
  let callIndex = 0;
  const client = fakeClient(async () => {
    callIndex++;
    if (callIndex === 1) await hold;
    return { text: '切替検証' };
  });
  const handler = bridge(client);
  const first = handler.complete(request('first'));
  for (let i = 0; i < 20 && client.calls.length === 0; i++) {
    await new Promise(resolve => setImmediate(resolve));
  }
  assert.equal(client.calls.length, 1);
  const second = handler.complete(request('second'));
  for (let i = 0; i < 20 && handler.stats().requestsMade < 2; i++) {
    await new Promise(resolve => setImmediate(resolve));
  }
  assert.equal(handler.stats().requestsMade, 2);
  client.session = { status: 'connected', sharing: true, profileId: 'profile-b' };
  release();
  await first;
  await assert.rejects(second, /account|profile|changed/i);
  assert.equal(client.calls.length, 1);
});

test('text-only content parts from BabelDOC are accepted without image or tool support', async () => {
  const client = fakeClient();
  const payload = request();
  payload.messages[1].content = [{ type: 'text', text: 'English paragraph __MATH_0__' }];
  await bridge(client).complete(payload);
  assert.equal(client.calls[0].input[0].content, 'English paragraph __MATH_0__');
});

test('local quota and usage 429 errors are exposed as non-retryable HTTP statuses', async (t) => {
  const client = fakeClient(async () => {
    throw Object.assign(new Error('No more sharing usage'), {
      code: 'subscription_sharing_usage_limit_exceeded',
    });
  });
  const server = createLoopbackServer({ bridge: bridge(client), proxySecret: 'local-secure-secret' });
  const info = await server.listen(0);
  t.after(() => server.close());
  const send = (text) => fetch('http://127.0.0.1:' + info.port + '/v1/chat/completions', {
    method: 'POST', headers: { authorization: 'Bearer local-secure-secret',
      'content-type': 'application/json' },
    body: JSON.stringify(request(text)),
  });
  const first = await send('first');
  assert.equal(first.status, 403); // native client must not retry 429 a hundred times
  const second = await send('second');
  assert.equal(second.status, 403);
  assert.equal(client.calls.length, 1);
});

test('a plan sharing limit stops already queued unique requests before any second model call', async () => {
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  const client = fakeClient(async () => {
    await pending;
    throw Object.assign(new Error('sharing exhausted'), {
      code: 'subscription_sharing_usage_limit_exceeded',
    });
  });
  const handler = bridge(client);
  const first = handler.complete(request('first'));
  const second = handler.complete(request('second'));
  for (let i = 0; i < 20 && handler.stats().requestsMade < 2; i++) {
    await new Promise(resolve => setImmediate(resolve));
  }
  assert.equal(handler.stats().requestsMade, 2);
  release();
  await assert.rejects(first, /sharing exhausted/);
  await assert.rejects(second, /paused|usage limit|sharing exhausted/i);
  assert.equal(client.calls.length, 1);
});

test('generic provider transport failures also stop native automatic HTTP retries', async (t) => {
  const client = fakeClient(async () => {
    throw new Error('transient failure with private source text');
  });
  const server = createLoopbackServer({ bridge: bridge(client), proxySecret: 'local-test-secret' });
  const info = await server.listen(0);
  t.after(() => server.close());
  const response = await fetch('http://127.0.0.1:' + info.port + '/v1/chat/completions', {
    method: 'POST',
    headers: { authorization: 'Bearer local-test-secret', 'content-type': 'application/json' },
    body: JSON.stringify(request()),
  });
  assert.equal(response.status, 403);
  const json = await response.json();
  assert.doesNotMatch(JSON.stringify(json), /private source text/);
  assert.equal(client.calls.length, 1);
});
