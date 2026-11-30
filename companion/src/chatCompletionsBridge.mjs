import { createHash, randomUUID, timingSafeEqual } from 'node:crypto';
import { createServer } from 'node:http';

export const BRIDGE_LIMITS = Object.freeze({
  maxRequests: 8,
  maxInputCharsPerRequest: 4_000,
  maxTotalInputChars: 30_000,
  maxResponseChars: 64_000,
  maxBodyBytes: 128 * 1024,
});
const STOP_CODES = new Set([
  'subscription_sharing_usage_limit_exceeded',
  'subscription_sharing_user_not_eligible',
]);

export class BridgeError extends Error {
  constructor(message, status = 400, code = 'invalid_request') {
    super(message);
    this.name = 'BridgeError';
    this.status = status;
    this.code = code;
  }
}

function validLimits(overrides = {}) {
  const limits = { ...BRIDGE_LIMITS, ...overrides };
  for (const [name, value] of Object.entries(limits)) {
    if (!Number.isSafeInteger(value) || value < 1) {
      throw new Error('Invalid bridge limit: ' + name);
    }
  }
  return limits;
}

function normalize(body, selectedModel, alias, limits) {
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    throw new BridgeError('JSON request object required.');
  }
  if (body.model !== alias && body.model !== selectedModel) {
    throw new BridgeError('Model substitution denied.', 400, 'invalid_model');
  }
  if (body.tools || body.tool_choice || body.functions || body.function_call ||
    body.n && body.n !== 1 || body.stream !== undefined && typeof body.stream !== 'boolean') {
    throw new BridgeError('Unsupported generation option.', 400, 'unsupported_option');
  }
  if (!Array.isArray(body.messages) || body.messages.length < 1 || body.messages.length > 64) {
    throw new BridgeError('A bounded messages array is required.');
  }
  const instructions = [], input = [];
  let inputChars = 0;
  for (const message of body.messages) {
    if (!message || typeof message !== 'object' ||
      !['system', 'developer', 'user', 'assistant'].includes(message.role)) {
      throw new BridgeError('Only text-only chat messages are allowed.');
    }
    const content = typeof message.content === 'string' ? message.content :
      Array.isArray(message.content) && message.content.length &&
      message.content.every(part => part?.type === 'text' && typeof part.text === 'string')
        ? message.content.map(part => part.text).join('') : null;
    if (typeof content !== 'string') {
      throw new BridgeError('Only text-only chat messages are allowed.');
    }
    inputChars += content.length;
    if (message.role === 'system') instructions.push(content);
    else input.push({ role: message.role, content });
  }
  if (!input.some(m => m.role === 'user')) {
    throw new BridgeError('At least one user message required.');
  }
  if (inputChars > limits.maxInputCharsPerRequest) {
    throw new BridgeError('Input character limit exceeded.', 429, 'input_limit_exceeded');
  }
  return { instructions: instructions.join('\n\n'), input, inputChars, stream: body.stream === true };
}

function completion(text, alias) {
  if (typeof text !== 'string' || !text.trim()) {
    throw new BridgeError('ChatGPT returned empty or incomplete output.', 502, 'incomplete_response');
  }
  return {
    id: 'chatcmpl-pdftr-' + randomUUID(),
    object: 'chat.completion',
    created: Math.floor(Date.now() / 1000),
    model: alias,
    choices: [{ index: 0, message: { role: 'assistant', content: text }, finish_reason: 'stop' }],
  };
}

/**
 * Local-only adapter. All OAuth credentials remain inside the trusted client.
 * Calls are serialized and exact-match requests are coalesced. Inference is never retried.
 */
function cancelledError() {
  return new BridgeError('PDFTR local Companion request aborted.', 403, 'request_aborted');
}
function ensureActive(signal) {
  if (signal?.aborted) throw cancelledError();
}
/**
 * Each concurrent equivalent caller owns one waiter, not the SDK request.
 * Disconnecting one caller aborts the upstream inference only when the last
 * interested caller has gone away.
 */
function awaitEntry(entry, signal) {
  ensureActive(signal);
  entry.waiters++;
  return new Promise((resolve, reject) => {
    let settled = false;
    const finish = (aborted) => {
      if (settled) return false;
      settled = true;
      signal?.removeEventListener('abort', onAbort);
      entry.waiters--;
      if (aborted && entry.waiters === 0) entry.controller.abort();
      return true;
    };
    const onAbort = () => { if (finish(true)) reject(cancelledError()); };
    entry.run.then(
      value => { if (finish(false)) resolve(value); },
      error => { if (finish(false)) reject(error); },
    );
    if (signal) {
      signal.addEventListener('abort', onAbort, { once: true });
      if (signal.aborted) onAbort();
    }
  });
}

export function createChatCompletionsBridge({ client, model, alias = 'pdftr-siwc', limits = {} }) {
  if (!client || typeof client.getSession !== 'function' || typeof client.listModels !== 'function' ||
    typeof client.streamResponse !== 'function') throw new Error('Official SIWC client required.');
  if (typeof model !== 'string' || !model.trim()) throw new Error('Select an eligible ChatGPT model.');
  const caps = validLimits(limits);
  const cache = new Map(), pending = new Map();
  let serial = Promise.resolve(), requestCount = 0, totalInputChars = 0, cacheHits = 0;
  let stopped = false;

  async function complete(body, { signal } = {}) {
    ensureActive(signal);
    const normalized = normalize(body, model, alias, caps);
    const session = await client.getSession();
    ensureActive(signal);
    if (!session || session.status !== 'connected' || typeof session.profileId !== 'string') {
      throw new BridgeError('ChatGPT account is not connected.', 401, 'sign_in_required');
    }
    if (session.sharing !== true) {
      throw new BridgeError('ChatGPT plan sharing permission is not enabled.', 403, 'sharing_not_enabled');
    }
    if (stopped) throw new BridgeError('ChatGPT plan usage is paused after limit error.', 429, 'usage_paused');
    const models = await client.listModels();
    ensureActive(signal);
    if (!Array.isArray(models) || !models.some(m => m?.slug === model)) {
      throw new BridgeError('Selected model not in account catalog.', 403, 'model_not_available');
    }
    const identity = JSON.stringify({
      profileId: session.profileId, model, instructions: normalized.instructions, input: normalized.input,
    });
    const key = createHash('sha256').update(identity).digest('hex');
    const cached = cache.get(key);
    if (cached !== undefined) {
      cacheHits++;
      return completion(cached, alias);
    }
    if (pending.has(key)) {
      cacheHits++;
      return completion(await awaitEntry(pending.get(key), signal), alias);
    }
    if (requestCount >= caps.maxRequests) {
      throw new BridgeError('Per-session request limit reached.', 429, 'request_limit_exceeded');
    }
    if (totalInputChars + normalized.inputChars > caps.maxTotalInputChars) {
      throw new BridgeError('Total input character limit reached.', 429, 'input_limit_exceeded');
    }
    requestCount++;
    totalInputChars += normalized.inputChars;
    const entry = { controller: new AbortController(), waiters: 0, run: null };
    const run = serial.catch(() => {}).then(async () => {
      ensureActive(entry.controller.signal);
      // Do not send queued inference after disconnect, sharing revocation or profile change.
      const current = await client.getSession();
      ensureActive(entry.controller.signal);
      if (current?.status !== 'connected' || current.sharing !== true ||
        current.profileId !== session.profileId) {
        throw new BridgeError('Selected ChatGPT account changed while request was queued.',
          409, 'profile_changed');
      }
      if (stopped) {
        throw new BridgeError('ChatGPT plan usage is paused after limit error.',
          429, 'usage_paused');
      }
      let result;
      try {
        result = await client.streamResponse({
          model, input: normalized.input, instructions: normalized.instructions,
          signal: entry.controller.signal,
        });
      } catch (error) {
        if (STOP_CODES.has(error?.code)) stopped = true;
        throw error;
      }
      ensureActive(entry.controller.signal);
      const postSession = await client.getSession();
      ensureActive(entry.controller.signal);
      if (postSession?.status !== 'connected' || postSession.sharing !== true ||
        postSession.profileId !== session.profileId) {
        throw new BridgeError('Selected ChatGPT account changed during inference.',
          409, 'profile_changed');
      }
      const text = result?.text;
      if (typeof text !== 'string' || !text.trim()) {
        throw new BridgeError('ChatGPT returned empty or incomplete output.', 502, 'incomplete_response');
      }
      if (text.length > caps.maxResponseChars) {
        throw new BridgeError('Model output exceeded character limit.', 502, 'response_limit_exceeded');
      }
      cache.set(key, text);
      return text;
    });
    entry.run = run;
    serial = run.catch(() => {});
    pending.set(key, entry);
    run.then(
      () => { if (pending.get(key) === entry) pending.delete(key); },
      error => {
        if (STOP_CODES.has(error?.code)) stopped = true;
        if (pending.get(key) === entry) pending.delete(key);
      },
    );
    return completion(await awaitEntry(entry, signal), alias);
  }

  return {
    complete,
    stats() { return { requestsMade: requestCount, totalInputChars, cacheHits, stopped }; },
    limits: Object.freeze({ ...caps }),
    modelAlias: alias,
  };
}

function safeError(error) {
  // pdf2zh-next retries HTTP 429 and some 5xx responses extensively.
  // Every inference failure must be non-retryable at this protocol boundary.
  // Preserve a sanitized error code, never return an upstream prompt or token.
  const status = error instanceof BridgeError && [400, 401, 403].includes(error.status)
    ? error.status : 403;
  const code = typeof error?.code === 'string' && /^[a-z0-9_-]{1,80}$/.test(error.code)
    ? error.code : 'upstream_error';
  return { status, body: { error: { type: 'pdftr_local_companion_error',
    code, message: 'Companion request failed (' + code + '). No automatic retry.' } } };
}
function chunks(result) {
  const base = { id: result.id, object: 'chat.completion.chunk',
    created: result.created, model: result.model };
  return [
    { ...base, choices: [{ index: 0, delta: { role: 'assistant' }, finish_reason: null }] },
    { ...base, choices: [{ index: 0, delta: { content: result.choices[0].message.content }, finish_reason: null }] },
    { ...base, choices: [{ index: 0, delta: {}, finish_reason: 'stop' }] },
  ].map(data => 'data: ' + JSON.stringify(data) + '\n\n').join('') + 'data: [DONE]\n\n';
}
function authOk(authorization, secret) {
  if (typeof authorization !== 'string' || !authorization.startsWith('Bearer ')) return false;
  const supplied = Buffer.from(authorization.slice(7));
  const expected = Buffer.from(secret);
  return supplied.length === expected.length && timingSafeEqual(supplied, expected);
}

export function createLoopbackServer({ bridge, proxySecret }) {
  if (!bridge || typeof bridge.complete !== 'function') throw new Error('Translation bridge required.');
  if (typeof proxySecret !== 'string' || proxySecret.length < 8) throw new Error('Local proxy secret required.');
  // Non-secret, immutable server-instance ID prevents stale/mixed quota snapshots.
  const instanceId = randomUUID();
  let successfulResponses = 0, rejectedResponses = 0;
  const server = createServer(async (req, res) => {
    let isTranslation = false;
    const requestController = new AbortController();
    const abortDisconnected = () => {
      if (!res.writableEnded) requestController.abort();
    };
    req.once('aborted', abortDisconnected);
    res.once('close', abortDisconnected);
    const write = (status, payload) => {
      if (!res.headersSent) res.writeHead(status, {
        'content-type': 'application/json; charset=utf-8',
        'cache-control': 'no-store',
        'x-content-type-options': 'nosniff',
      });
      res.end(JSON.stringify(payload));
    };
    try {
      if (req.socket.remoteAddress !== '127.0.0.1') {
        return write(403, { error: { code: 'loopback_only' } });
      }
      const host = req.headers.host || '';
      if (!/^((127\.0\.0\.1)|(localhost)):\d{1,5}$/.test(host) || req.headers.origin) {
        return write(403, { error: { code: 'local_origin_only' } });
      }
      if (!authOk(req.headers.authorization, proxySecret)) {
        return write(401, { error: { code: 'unauthorized' } });
      }
      const path = new URL(req.url || '/', 'http://127.0.0.1').pathname;
      if (path === '/v1/pdftr/status' && req.method === 'GET') {
        const stats = bridge.stats();
        return write(200, {
          instanceId, modelAlias: bridge.modelAlias,
          requestCap: bridge.limits.maxRequests,
          successfulResponses, rejectedResponses,
          requestsMade: stats.requestsMade, cacheHits: stats.cacheHits,
          totalInputChars: stats.totalInputChars, stopped: stats.stopped,
        });
      }
      if (path === '/v1/models' && req.method === 'GET') {
        return write(200, { object: 'list', data: [{ id: bridge.modelAlias,
          object: 'model', owned_by: 'pdftr-siwc-local' }] });
      }
      if (path !== '/v1/chat/completions' || req.method !== 'POST') {
        return write(404, { error: { code: 'not_found' } });
      }
      isTranslation = true;
      if (!String(req.headers['content-type'] || '').startsWith('application/json')) {
        rejectedResponses++;
        return write(415, { error: { code: 'json_required' } });
      }
      if (Number(req.headers['content-length']) > bridge.limits.maxBodyBytes) {
        rejectedResponses++;
        return write(413, { error: { code: 'body_too_large' } });
      }
      const buffers = [];
      let bytes = 0;
      for await (const chunk of req) {
        bytes += chunk.length;
        if (bytes > bridge.limits.maxBodyBytes) {
          rejectedResponses++;
          return write(413, { error: { code: 'body_too_large' } });
        }
        buffers.push(chunk);
      }
      let body;
      try { body = JSON.parse(Buffer.concat(buffers).toString('utf8')); }
      catch { throw new BridgeError('Invalid JSON request.'); }
      const result = await bridge.complete(body, { signal: requestController.signal });
      ensureActive(requestController.signal);
      successfulResponses++;
      if (body.stream === true) {
        res.writeHead(200, { 'content-type': 'text/event-stream; charset=utf-8',
          'cache-control': 'no-store', 'x-content-type-options': 'nosniff' });
        res.end(chunks(result));
      } else write(200, result);
    } catch (error) {
      if (isTranslation) rejectedResponses++;
      const { status, body } = safeError(error);
      if (!res.writableEnded && !res.destroyed) write(status, body);
    }
  });
  return {
    listen(port = 0) {
      if (!Number.isInteger(port) || port < 0 || port > 65535) throw new Error('Invalid port');
      return new Promise((resolve, reject) => {
        server.once('error', reject);
        server.listen(port, '127.0.0.1', () => {
          server.off('error', reject);
          resolve({ host: '127.0.0.1', port: server.address().port });
        });
      });
    },
    close() {
      return new Promise((resolve, reject) => {
        server.close(error => error ? reject(error) : resolve());
        server.closeAllConnections();
      });
    },
  };
}
