import { attemptEpoch, attemptNumber, parseAttemptEpoch, nextJobProgress } from './jobProgress';
import { Hono } from 'hono'
import { cors } from 'hono/cors'
import { createRemoteJWKSet, jwtVerify, createLocalJWKSet } from 'jose'
import { isRetentionExemptIdentity, isServiceLimitExemptIdentity, retentionDaysForScope, usageLimitsForScope, pdfViewTokenMessage, isExpiredAt } from './retention'
import { publicFallbackProviderPlan, publicFallbackApiKeys, publicFallbackProviderTuning, publicFallbackRouteReady, GEMINI_PROXY_BASE_URL } from './publicFallback'
import { proxyGeminiChat, reserveGeminiAttempt, readGeminiBudgetStatus, readGatewayWeeklyUsage } from './geminiRelay'
import { parseWeeklyLimit, type WeeklyFreeState } from './weeklyFreeBudget'

function isOpenAICompatibleProvider(providerType: string | null | undefined): boolean {
  return providerType === "openai_compatible" || providerType === "openaicompatible";
}

const SUPPORTED_TARGET_LANGUAGES = new Set(['ja', 'en', 'zh', 'ko', 'fr', 'de', 'es']);

function securitySecret(env: Env, purpose: 'rate-limit' | 'receipt' | 'pdf-view'): string {
  const explicit = purpose === 'receipt'
    ? env.RECEIPT_SIGNING_SECRET
    : purpose === 'pdf-view'
      ? env.PDF_VIEW_TOKEN_SECRET
      : env.PUBLIC_RATE_LIMIT_SALT;
  const fallback = env.PUBLIC_RATE_LIMIT_SALT || env.PROXY_SECRET;
  const value = explicit || fallback;
  if (!value) throw new Error(`Missing server secret for ${purpose}`);
  return value;
}

function validateExternalProviderBaseUrl(raw: unknown): string | null {
  if (typeof raw !== 'string' || !raw.trim()) return null;
  try {
    const url = new URL(raw.trim());
    if (url.protocol !== 'https:' && url.protocol !== 'http:') return null;
    if (url.username || url.password || url.search || url.hash) return null;

    const hostname = url.hostname.toLowerCase().replace(/^\[|\]$/g, '');
    if (!hostname || hostname === 'localhost' || hostname.endsWith('.localhost')) return null;
    if (hostname === 'host.docker.internal' || hostname === 'gateway.docker.internal') return null;

    const ipv4 = hostname.match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/);
    if (ipv4) {
      const octets = ipv4.slice(1).map(Number);
      if (octets.some(v => v > 255)) return null;
      const [a, b] = octets;
      if (a === 0 || a === 10 || a === 127 || a >= 224) return null;
      if (a === 100 && b >= 64 && b <= 127) return null;
      if (a === 169 && b === 254) return null;
      if (a === 172 && b >= 16 && b <= 31) return null;
      if (a === 192 && b === 168) return null;
      if (a === 198 && (b === 18 || b === 19)) return null;
    } else if (hostname.includes(':')) {
      if (hostname === '::' || hostname === '::1' || /^f[cd]/.test(hostname) || /^fe[89ab]/.test(hostname)) return null;
    } else if (!hostname.includes('.')) {
      // Single-label DNS names are normally private/LAN names.
      return null;
    }

    return url.toString().replace(/\/$/, '');
  } catch {
    return null;
  }
}


export type Env = {
  DB: D1Database;
  PDF2ZH_PRIVATE_API?: Fetcher;
  PRIVATE_API_BASE_URL?: string;

  AUTH_MODE: string;
  PROXY_SECRET: string;
  AGENT_TOKEN: string;
  CORS_ORIGIN: string;
  FIREBASE_PROJECT_ID: string;
  USER_SETTINGS_SECRET?: string;
  PC_API_VPC?: Fetcher;

  TURNSTILE_SECRET_KEY?: string;
  TURNSTILE_TEST_BYPASS?: string;
  PUBLIC_RATE_LIMIT_SALT?: string;
  PDF_VIEW_TOKEN_SECRET?: string;
  RECEIPT_SIGNING_SECRET?: string;

  PUBLIC_FALLBACK_LLM_ENABLED?: string;
  PUBLIC_FALLBACK_LLM_SOURCE?: string;
  PUBLIC_FALLBACK_LLM_BASE_URL?: string;
  PUBLIC_FALLBACK_LLM_MODEL?: string;
  PUBLIC_FALLBACK_LLM_API_KEY?: string;
  PUBLIC_FALLBACK_LLM_API_KEY_2?: string;
  PUBLIC_FALLBACK_GEMINI_API_KEY?: string;
  PDFTR_GEMINI_PROXY_TOKEN?: string;
  GEMINI_GATEWAY_BEARER?: string;
  GEMINI_GATEWAY?: Fetcher;
  PDFTR_FREE_WEEKLY_REQUEST_LIMIT?: string;
  SILICONFLOW_API_KEY?: string;
  SMOKE_TOKEN?: string;
}

// --- Crypto Helpers for User LLM Settings ---
async function getCryptoKey(secretB64: string): Promise<CryptoKey> {
  const rawKey = Uint8Array.from(atob(secretB64), c => c.charCodeAt(0));
  return crypto.subtle.importKey('raw', rawKey, { name: 'AES-GCM' }, false, ['encrypt', 'decrypt']);
}

function encodeStr(str: string): Uint8Array { return new TextEncoder().encode(str); }
function decodeStr(buf: ArrayBuffer): string { return new TextDecoder().decode(buf); }
function toBase64(buf: ArrayBuffer): string { return btoa(String.fromCharCode(...new Uint8Array(buf))); }
function fromBase64(b64: string): Uint8Array { return Uint8Array.from(atob(b64), c => c.charCodeAt(0)); }

async function encryptApiKey(apiKey: string, secretB64: string, aadStr: string) {
  const key = await getCryptoKey(secretB64);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ciphertext = await crypto.subtle.encrypt(
    { name: 'AES-GCM', iv, additionalData: encodeStr(aadStr) },
    key,
    encodeStr(apiKey)
  );
  return { ciphertext: toBase64(ciphertext), iv: toBase64(iv.buffer), keyVersion: 'v1' };
}

async function decryptApiKey(ciphertextB64: string, ivB64: string, secretB64: string, aadStr: string) {
  try {
    const key = await getCryptoKey(secretB64);
    const iv = fromBase64(ivB64);
    const ciphertext = fromBase64(ciphertextB64);
    const plaintext = await crypto.subtle.decrypt(
      { name: 'AES-GCM', iv, additionalData: encodeStr(aadStr) },
      key,
      ciphertext
    );
    return decodeStr(plaintext);
  } catch (e) {
    throw new Error('decryption_failed');
  }
}

async function buildPublicFallbackSnapshots(env: Env, jobId: string): Promise<any[] | null> {
  if (env.PUBLIC_FALLBACK_LLM_ENABLED !== 'true') return null;
  if (!publicFallbackRouteReady(env.PUBLIC_FALLBACK_LLM_BASE_URL, env)) return null;

  const fallbackKeys = publicFallbackApiKeys(env.PUBLIC_FALLBACK_LLM_BASE_URL, env);
  const plan = publicFallbackProviderPlan(
    env.PUBLIC_FALLBACK_LLM_SOURCE,
    env.PUBLIC_FALLBACK_LLM_BASE_URL,
    env.PUBLIC_FALLBACK_LLM_MODEL,
    fallbackKeys.length,
  );
  if (!plan) return null;
  if (plan.some(provider => provider.usesServerApiKey) && !env.USER_SETTINGS_SECRET) return null;

  const snapshots: any[] = [];
  for (const provider of plan) {
    let encKey = null;
    let iv = null;
    let keyVersion = 'builtin:none';
    let legacyEncKey = null;
    let legacyIv = null;
    let legacyKeyVersion = 'builtin:none';

    const fallbackKey = provider.serverApiKeyIndex === null ? null : fallbackKeys[provider.serverApiKeyIndex];
    if (provider.usesServerApiKey && fallbackKey && env.USER_SETTINGS_SECRET) {
      const enc = await encryptApiKey(fallbackKey, env.USER_SETTINGS_SECRET, `job_api_provider:${jobId}`);
      encKey = enc.ciphertext;
      iv = enc.iv;
      keyVersion = enc.keyVersion;

      const legacyEnc = await encryptApiKey(fallbackKey, env.USER_SETTINGS_SECRET, `job_llm_snapshot:${jobId}`);
      legacyEncKey = legacyEnc.ciphertext;
      legacyIv = legacyEnc.iv;
      legacyKeyVersion = legacyEnc.keyVersion;
    }

    const gatewayTuning = publicFallbackProviderTuning(provider.baseUrl);
    snapshots.push({
      display_name: provider.displayName,
      provider_type: provider.providerType,
      base_url: provider.baseUrl,
      model: provider.model,
      encrypted_api_key: encKey,
      api_key_iv: iv,
      api_key_key_version: keyVersion,
      legacy_encrypted_api_key: legacyEncKey,
      legacy_api_key_iv: legacyIv,
      legacy_api_key_key_version: legacyKeyVersion,
      priority: provider.priority,
      timeout_seconds: gatewayTuning.timeoutSeconds,
      reasoning_effort: gatewayTuning.reasoningEffort,
    });
  }
  return snapshots;
}

async function hmacSha256Hex(secret: string, data: string): Promise<string> {
  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey(
    'raw',
    encoder.encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign']
  );
  const signature = await crypto.subtle.sign('HMAC', key, encoder.encode(data));
  return Array.from(new Uint8Array(signature)).map(b => b.toString(16).padStart(2, '0')).join('');
}

function timingSafeEqual(a: unknown, b: unknown): boolean {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  let mismatch = 0;
  for (let i = 0; i < a.length; ++i) {
    mismatch |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return mismatch === 0;
}

async function sha256Hex(message: string): Promise<string> {
  const hashBuffer = await crypto.subtle.digest('SHA-256', encodeStr(message));
  const hashArray = Array.from(new Uint8Array(hashBuffer));
  return hashArray.map(b => b.toString(16).padStart(2, '0')).join('');
}

async function verifyTurnstile(token: string, secretKey: string | undefined, testBypass: string | undefined): Promise<boolean> {
  if (testBypass === 'true') return true;
  if (!secretKey || !token) return false;

  const formData = new FormData();
  formData.append('secret', secretKey);
  formData.append('response', token);

  try {
    const result = await fetch('https://challenges.cloudflare.com/turnstile/v0/siteverify', {
      body: formData,
      method: 'POST',
    });
    const outcome = await result.json() as any;
    return !!outcome.success;
  } catch (e) {
    return false;
  }
}

async function checkRateLimit(db: D1Database, key: string, limit: number, windowMs: number): Promise<boolean> {
  const now = new Date();
  const windowStart = new Date(now.getTime() - windowMs).toISOString();

  await db.prepare(`
    INSERT INTO public_rate_limits (key, window_start, count)
    VALUES (?, ?, 1)
    ON CONFLICT(key) DO UPDATE SET
      count = CASE WHEN window_start < ? THEN 1 ELSE count + 1 END,
      window_start = CASE WHEN window_start < ? THEN ? ELSE window_start END,
      updated_at = ?
  `).bind(key, now.toISOString(), windowStart, windowStart, now.toISOString(), now.toISOString()).run();

  const record = await db.prepare(`SELECT count FROM public_rate_limits WHERE key = ?`).bind(key).first();
  if (!record) return false;
  return (record.count as number) <= limit;
}


async function ensureUserProviders(env: Env, uid: string) {
  const { results } = await env.DB.prepare(`SELECT * FROM user_api_providers WHERE user_id = ? ORDER BY priority ASC, created_at ASC`).bind(uid).all();
  if (results.length > 0) return results;

  const oldSettings = await env.DB.prepare(`SELECT llm_source, llm_base_url, llm_model, encrypted_api_key, api_key_iv, api_key_key_version FROM user_llm_settings WHERE user_id = ?`).bind(uid).first();
  if (oldSettings && oldSettings.encrypted_api_key && oldSettings.llm_source) {
    const newId = crypto.randomUUID();

    let encKey: string | null = oldSettings.encrypted_api_key as string;
    let iv: string | null = oldSettings.api_key_iv as string;
    let keyVersion = (oldSettings.api_key_key_version as string) || 'v1';

    if (env.USER_SETTINGS_SECRET && encKey && iv) {
      try {
        const plainKey = await decryptApiKey(
          encKey,
          iv,
          env.USER_SETTINGS_SECRET,
          `user_llm_settings:${uid}`
        );
        const reEncrypted = await encryptApiKey(
          plainKey,
          env.USER_SETTINGS_SECRET,
          `user_api_provider:${uid}`
        );
        encKey = reEncrypted.ciphertext;
        iv = reEncrypted.iv;
        keyVersion = reEncrypted.keyVersion;
      } catch (e) {
        // Never copy ciphertext into a provider row under a different AAD/context:
        // it would be permanently undecryptable and make future jobs fail.
        console.error("Migration decryption failed; migrating provider without the unusable key", e);
        encKey = null;
        iv = null;
        keyVersion = 'v1';
      }
    } else {
      encKey = null;
      iv = null;
      keyVersion = 'v1';
    }

    let displayName = isOpenAICompatibleProvider(oldSettings.llm_source as string) ? 'Ollama' :
                      (oldSettings.llm_source as string).charAt(0).toUpperCase() + (oldSettings.llm_source as string).slice(1);

    await env.DB.prepare(`
      INSERT INTO user_api_providers (id, user_id, display_name, provider_type, base_url, model, encrypted_api_key, api_key_iv, api_key_key_version, priority, enabled)
      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1)
    `).bind(newId, uid, displayName, oldSettings.llm_source, oldSettings.llm_base_url, oldSettings.llm_model, encKey, iv, keyVersion).run();
    const res2 = await env.DB.prepare(`SELECT * FROM user_api_providers WHERE user_id = ? ORDER BY priority ASC, created_at ASC`).bind(uid).all();
    return res2.results;
  }
  return [];
}

async function fetchPrivateApi(
  env: Env,
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  const base = env.PRIVATE_API_BASE_URL || 'http://localhost';
  const targetUrl = new URL(path, base);

  const headers = new Headers(init.headers);
  if (env.PROXY_SECRET) {
    headers.set("X-Proxy-Secret", env.PROXY_SECRET);
  }

  const request = new Request(targetUrl.toString(), {
    ...init,
    headers,
  });

  if (env.PC_API_VPC) {
    return env.PC_API_VPC.fetch(request);
  }

  // local/mock E2E用
  if (env.PRIVATE_API_BASE_URL) {
    return fetch(request);
  }

  throw new Error("private API binding is not configured");
}

type Variables = {
  uid: string
  retentionExempt: boolean
}

const app = new Hono<{ Bindings: Env, Variables: Variables }>()

app.use('*', async (c, next) => {
  const origin = c.env.CORS_ORIGIN || '*'
  return cors({
    origin: origin,
    allowHeaders: ['Content-Type', 'Authorization', 'X-Proxy-Secret', 'X-Turnstile-Token'],
    allowMethods: ['POST', 'GET', 'PUT', 'DELETE', 'OPTIONS'],
    exposeHeaders: ['Content-Length'],
    maxAge: 600,
  })(c, next)
})


app.get('/health/pc-api', async (c) => {
  try {
    let resp;
    if (c.env.PC_API_VPC) {
      resp = await c.env.PC_API_VPC.fetch("http://pc-api:8081/internal/healthz", {
        headers: { "X-Proxy-Secret": c.env.PROXY_SECRET },
        signal: AbortSignal.timeout(2000)
      });
    } else {
      resp = await fetchPrivateApi(c.env, '/internal/healthz', { signal: AbortSignal.timeout(2000) });
    }
    if (resp.ok) {
      let data = {};
      try {
        data = await resp.json();
      } catch(e) {
        // fallback
      }
      return c.json({ ok: true, status: 'online', ...data });
    } else {
      return c.json({ ok: false, status: 'offline', message: "PC conversion server is not reachable" });
    }
  } catch (err) {
    return c.json({ ok: false, status: 'offline', message: "PC conversion server is not reachable" });
  }
});

// Authentication is enforced by proxyGeminiChat. Never accept an unauthenticated LLM request.
app.post('/internal/gemini/v1/chat/completions', (c) => proxyGeminiChat(c.req.raw,c.env));
// Only the dedicated Gateway bearer can reserve a Free upstream attempt.
app.post('/internal/gemini/budget/reserve', (c) => reserveGeminiAttempt(c.req.raw,c.env));
app.get('/internal/gemini/budget/status', (c) => readGeminiBudgetStatus(c.req.raw,c.env));

app.get('/healthz', (c) => {
  return c.json({
    ok: true,
    // @ts-ignore
    run_id: c.env.E2E_RUN_ID ?? null,
  });
});

const JWKS_URI = 'https://www.googleapis.com/robot/v1/metadata/jwk/securetoken@system.gserviceaccount.com'
const JWKS = createRemoteJWKSet(new URL(JWKS_URI))

type FirebaseIdentity = {
  uid: string
  email: string | null
  emailVerified: boolean
}

async function verifyFirebaseIdentity(token: string, projectId: string, authMode: string, env: Env): Promise<FirebaseIdentity> {
  if (!token) throw new Error("No token")
  if (authMode === 'mock') {
    if (token === 'mock-retention-exempt') {
      return { uid: 'mock-retention-exempt', email: 'nziq53@gmail.com', emailVerified: true }
    }
    if (token.startsWith('mock-')) return { uid: 'mock-user-123', email: null, emailVerified: false }
    throw new Error('Invalid mock token')
  }

  try {
    let jwks;
    // @ts-ignore
    if (env.FIREBASE_JWKS_OVERRIDE_JSON) {
      // @ts-ignore
      jwks = createLocalJWKSet(JSON.parse(env.FIREBASE_JWKS_OVERRIDE_JSON))
    } else {
      jwks = JWKS
    }

    // @ts-ignore
    let issuer = env.FIREBASE_ISSUER_OVERRIDE || `https://securetoken.google.com/${projectId}`;

    const { payload } = await jwtVerify(token, jwks, {
      issuer: issuer,
      audience: projectId,
    })

    if (!payload.sub) {
      throw new Error("Missing sub in token")
    }

    return {
      uid: payload.sub,
      email: typeof payload.email === 'string' ? payload.email : null,
      emailVerified: payload.email_verified === true,
    }
  } catch (e: any) {
    throw new Error(`Invalid Firebase token: ${e.message}`)
  }
}

const authMiddleware = async (c: any, next: any) => {
  if (c.req.method === 'OPTIONS') return next()
  const authHeader = c.req.header('Authorization')
  if (!authHeader || !authHeader.startsWith('Bearer ')) {
    return c.json({ error: 'Unauthorized' }, 401)
  }
  const token = authHeader.split(' ')[1]
  try {
    const identity = await verifyFirebaseIdentity(token, c.env.FIREBASE_PROJECT_ID, c.env.AUTH_MODE || 'firebase', c.env)
    const retentionExempt = isRetentionExemptIdentity(identity.email, identity.emailVerified)
    c.set('uid', identity.uid)
    c.set('retentionExempt', retentionExempt)
    if (retentionExempt) {
      await c.env.DB.prepare(`
        UPDATE jobs
        SET retention_exempt = 1, download_expires_at = NULL
        WHERE user_id = ?
          AND owner_type <> 'public'
          AND (retention_exempt <> 1 OR download_expires_at IS NOT NULL)
      `).bind(identity.uid).run()
    }
    await next()
  } catch (e) {
    return c.json({ error: 'Unauthorized' }, 401)
  }
}

// apply auth middleware explicitly for GET /jobs routes later
app.use('/settings/*', authMiddleware)


app.get('/settings/api/basic', async (c) => {
  const uid = c.get('uid') as string;
  let default_target_language = 'ja';
  const basicSettings = await c.env.DB.prepare(`SELECT language FROM user_basic_settings WHERE user_id = ?`).bind(uid).first();
  if (basicSettings && basicSettings.language) {
    default_target_language = basicSettings.language as string;
  }

  const providers = await ensureUserProviders(c.env, uid);
  const ollamaProvider = providers.find((p: any) => isOpenAICompatibleProvider(p.provider_type)) || providers[0];

  let has_api_key = false;
  let api_key_last4 = null;

  if (ollamaProvider && ollamaProvider.encrypted_api_key) {
    has_api_key = true;
    if (c.env.USER_SETTINGS_SECRET && ollamaProvider.api_key_iv) {
      try {
        const plainKey = await decryptApiKey(
          ollamaProvider.encrypted_api_key as string,
          ollamaProvider.api_key_iv as string,
          c.env.USER_SETTINGS_SECRET,
          `user_api_provider:${uid}`
        );
        if (plainKey.length >= 4) {
          api_key_last4 = plainKey.slice(-4);
        } else {
          api_key_last4 = plainKey;
        }
      } catch (e) {
        console.error("Failed to decrypt for last4", e);
      }
    }
  }

  return c.json({
    default_target_language,
    ollama: {
      has_api_key,
      api_key_last4
    }
  });
});

app.put('/settings/api/basic', async (c) => {
  const uid = c.get('uid') as string;
  const body = await c.req.json();
  const { default_target_language, ollama_api_key, clear_ollama_api_key } = body;

  if (default_target_language !== undefined) {
    if (typeof default_target_language !== 'string' || !SUPPORTED_TARGET_LANGUAGES.has(default_target_language)) {
      return c.json({ error: 'invalid_target_language' }, 400);
    }
    await c.env.DB.prepare(`
      INSERT INTO user_basic_settings (user_id, language, updated_at)
      VALUES (?, ?, CURRENT_TIMESTAMP)
      ON CONFLICT(user_id) DO UPDATE SET
        language = excluded.language,
        updated_at = CURRENT_TIMESTAMP
    `).bind(uid, default_target_language).run();
  }

  if (ollama_api_key !== undefined || clear_ollama_api_key) {
    const providers = await ensureUserProviders(c.env, uid);
    let providerToUpdate = providers.find((p: any) => isOpenAICompatibleProvider(p.provider_type));
    if (!providerToUpdate && providers.length > 0) {
      providerToUpdate = providers[0];
    }

    if (providerToUpdate) {
      let newEncryptedKey = providerToUpdate.encrypted_api_key as string | null;
      let newIv = providerToUpdate.api_key_iv as string | null;
      let newKeyVersion = providerToUpdate.api_key_key_version as string;

      if (clear_ollama_api_key) {
        newEncryptedKey = null;
        newIv = null;
      } else if (ollama_api_key) {
        if (!c.env.USER_SETTINGS_SECRET) return c.json({ error: 'server_configuration_error' }, 500);
        const enc = await encryptApiKey(ollama_api_key, c.env.USER_SETTINGS_SECRET, `user_api_provider:${uid}`);
        newEncryptedKey = enc.ciphertext;
        newIv = enc.iv;
        newKeyVersion = enc.keyVersion;
      }

      await c.env.DB.prepare(`
        UPDATE user_api_providers SET
          base_url = CASE WHEN base_url IS NULL OR base_url = '' OR base_url = 'Default URL' THEN 'https://ollama.com/v1' ELSE base_url END,
          model = CASE WHEN model IS NULL OR model = '' OR model = 'Default Model' THEN 'gemma4:31b-cloud' ELSE model END,
          timeout_seconds = coalesce(timeout_seconds, 500),
          reasoning_effort = coalesce(reasoning_effort, 'high'),
          encrypted_api_key = ?,
          api_key_iv = ?,
          api_key_key_version = ?,
          updated_at = CURRENT_TIMESTAMP
        WHERE id = ? AND user_id = ?
      `).bind(newEncryptedKey, newIv, newKeyVersion, providerToUpdate.id, uid).run();
    } else if (ollama_api_key && !clear_ollama_api_key) {
      if (!c.env.USER_SETTINGS_SECRET) return c.json({ error: 'server_configuration_error' }, 500);
      const enc = await encryptApiKey(ollama_api_key, c.env.USER_SETTINGS_SECRET, `user_api_provider:${uid}`);
      await c.env.DB.prepare(`
        INSERT INTO user_api_providers (id, user_id, display_name, provider_type, base_url, model, encrypted_api_key, api_key_iv, api_key_key_version, priority, enabled, timeout_seconds, reasoning_effort)
        VALUES (?, ?, 'Ollama', 'openai_compatible', 'https://ollama.com/v1', 'gemma4:31b-cloud', ?, ?, ?, 1, 1, 500, 'high')
      `).bind(crypto.randomUUID(), uid, enc.ciphertext, enc.iv, enc.keyVersion).run();
    }
  }

  return c.json({ success: true });
});

app.get('/settings/api/providers', async (c) => {
  const uid = c.get('uid') as string;
  const providers = (await ensureUserProviders(c.env, uid)) as any[];
  return c.json(providers.map((p: any) => ({
    id: p.id,
    display_name: p.display_name,
    provider_type: p.provider_type,
    base_url: p.base_url,
    model: p.model,
    priority: p.priority,
    enabled: p.enabled,
    timeout_seconds: p.timeout_seconds,
    reasoning_effort: p.reasoning_effort,
    has_api_key: !!p.encrypted_api_key,
    created_at: p.created_at
  })));
});

app.post('/settings/api/providers', async (c) => {
  const uid = c.get('uid') as string;
  const body = await c.req.json();
  const { display_name, provider_type, base_url, model, api_key, enabled, timeout_seconds, reasoning_effort } = body;

  if (!display_name) return c.json({ error: 'missing_display_name', message: 'Display name is required.' }, 400);
  if (!provider_type) return c.json({ error: 'missing_provider_type', message: 'Provider type is required.' }, 400);

  let finalBaseUrl = base_url ?? '';
  let finalModel = model ?? '';

  if (provider_type === 'siliconflow_free') {
    finalBaseUrl = '';
    finalModel = '';
  } else {
    if (!base_url) return c.json({ error: 'missing_base_url', message: 'Base URL is required.' }, 400);
    if (!model) return c.json({ error: 'missing_model', message: 'Model is required.' }, 400);
    const validatedUrl = validateExternalProviderBaseUrl(base_url);
    if (!validatedUrl) return c.json({ error: 'invalid_url', message: 'Base URL must be a public HTTP(S) endpoint.' }, 400);
    finalBaseUrl = validatedUrl;
  }
  if (String(display_name).length > 120) return c.json({ error: 'display_name_too_long' }, 400);
  if (String(finalModel).length > 255) return c.json({ error: 'model_too_long' }, 400);
  if (api_key && String(api_key).length > 2048) return c.json({ error: 'api_key_too_long' }, 400);

  if (timeout_seconds !== undefined && timeout_seconds !== null && timeout_seconds !== '') {
    const t = Number(timeout_seconds);
    if (isNaN(t) || t <= 0) return c.json({ error: 'invalid_timeout', message: 'Timeout must be a positive number.' }, 400);
  }

  if (api_key === "") {
    return c.json({ error: 'invalid_api_key', message: 'API key cannot be empty.' }, 400);
  }

  const finalTimeout = (timeout_seconds === undefined || timeout_seconds === null || timeout_seconds === '') ? null : Number(timeout_seconds);
  const finalReasoning = (reasoning_effort === undefined || reasoning_effort === '') ? null : reasoning_effort;
  const finalEnabled = enabled !== undefined ? (enabled ? 1 : 0) : 1;

  let newEncryptedKey = null;
  let newIv = null;
  let newKeyVersion = 'v1';

  if (api_key) {
    if (!c.env.USER_SETTINGS_SECRET) return c.json({ error: 'server_configuration_error', message: 'Missing secret' }, 500);
    const enc = await encryptApiKey(api_key, c.env.USER_SETTINGS_SECRET, `user_api_provider:${uid}`);
    newEncryptedKey = enc.ciphertext;
    newIv = enc.iv;
    newKeyVersion = enc.keyVersion;
  }

  const existingCount = (await c.env.DB.prepare(`SELECT COUNT(*) as c FROM user_api_providers WHERE user_id = ?`).bind(uid).first())?.c as number || 0;

  const id = crypto.randomUUID();
  await c.env.DB.prepare(`
    INSERT INTO user_api_providers (id, user_id, display_name, provider_type, base_url, model, encrypted_api_key, api_key_iv, api_key_key_version, priority, enabled, timeout_seconds, reasoning_effort)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
  `).bind(id, uid, display_name, provider_type, finalBaseUrl, finalModel, newEncryptedKey, newIv, newKeyVersion, existingCount + 1, finalEnabled, finalTimeout, finalReasoning).run();

  return c.json({ id });
});

app.put('/settings/api/providers/:id', async (c) => {
  const uid = c.get('uid') as string;
  const id = c.req.param('id');
  const body = await c.req.json();
  const { display_name, provider_type, base_url, model, api_key, clear_api_key, enabled, timeout_seconds, reasoning_effort } = body;

  const existing = await c.env.DB.prepare(`SELECT * FROM user_api_providers WHERE id = ? AND user_id = ?`).bind(id, uid).first();
  if (!existing) return c.json({ error: 'not_found' }, 404);

  if (display_name !== undefined && !display_name) return c.json({ error: 'missing_display_name', message: 'Display name cannot be empty.' }, 400);

  const targetType = provider_type !== undefined ? provider_type : existing.provider_type;
  let targetBaseUrl = base_url !== undefined ? base_url : existing.base_url;
  let targetModel = model !== undefined ? model : existing.model;

  if (targetType === 'siliconflow_free') {
    targetBaseUrl = '';
    targetModel = '';
  } else {
    if (!targetBaseUrl) return c.json({ error: 'missing_base_url', message: 'Base URL is required.' }, 400);
    if (!targetModel) return c.json({ error: 'missing_model', message: 'Model is required.' }, 400);
    const validatedUrl = validateExternalProviderBaseUrl(targetBaseUrl);
    if (!validatedUrl) return c.json({ error: 'invalid_url', message: 'Base URL must be a public HTTP(S) endpoint.' }, 400);
    targetBaseUrl = validatedUrl;
  }
  if (display_name !== undefined && String(display_name).length > 120) return c.json({ error: 'display_name_too_long' }, 400);
  if (String(targetModel).length > 255) return c.json({ error: 'model_too_long' }, 400);
  if (api_key && String(api_key).length > 2048) return c.json({ error: 'api_key_too_long' }, 400);

  if (timeout_seconds !== undefined && timeout_seconds !== null && timeout_seconds !== '') {
    const t = Number(timeout_seconds);
    if (isNaN(t) || t <= 0) return c.json({ error: 'invalid_timeout', message: 'Timeout must be a positive number.' }, 400);
  }

  if (api_key === "") {
    return c.json({ error: 'invalid_api_key', message: 'API Key cannot be empty. Use clear_api_key to remove.' }, 400);
  }

  const finalTimeout = (timeout_seconds === undefined) ? existing.timeout_seconds : (timeout_seconds === null || timeout_seconds === '' ? null : Number(timeout_seconds));
  const finalReasoning = (reasoning_effort === undefined) ? existing.reasoning_effort : (reasoning_effort === '' ? null : reasoning_effort);
  const finalEnabled = (enabled === undefined) ? existing.enabled : (enabled ? 1 : 0);

  let newEncryptedKey = existing.encrypted_api_key as string | null;
  let newIv = existing.api_key_iv as string | null;
  let newKeyVersion = existing.api_key_key_version as string;

  if (clear_api_key) {
    newEncryptedKey = null;
    newIv = null;
  } else if (api_key && api_key !== "") {
    if (!c.env.USER_SETTINGS_SECRET) return c.json({ error: 'server_configuration_error' }, 500);
    const enc = await encryptApiKey(api_key, c.env.USER_SETTINGS_SECRET, `user_api_provider:${uid}`);
    newEncryptedKey = enc.ciphertext;
    newIv = enc.iv;
    newKeyVersion = enc.keyVersion;
  }

  await c.env.DB.prepare(`
    UPDATE user_api_providers SET
      display_name = coalesce(?, display_name),
      provider_type = coalesce(?, provider_type),
      base_url = coalesce(?, base_url),
      model = coalesce(?, model),
      encrypted_api_key = ?,
      api_key_iv = ?,
      api_key_key_version = coalesce(?, api_key_key_version),
      enabled = ?,
      timeout_seconds = ?,
      reasoning_effort = ?,
      updated_at = CURRENT_TIMESTAMP
    WHERE id = ? AND user_id = ?
  `).bind(
    display_name ?? null,
    provider_type ?? null,
    targetBaseUrl ?? null,
    targetModel ?? null,
    newEncryptedKey,
    newIv,
    newKeyVersion,
    finalEnabled,
    finalTimeout,
    finalReasoning,
    id,
    uid
  ).run();

  return c.json({ success: true });
});

app.delete('/settings/api/providers/:id', async (c) => {
  const uid = c.get('uid') as string;
  const id = c.req.param('id');
  await c.env.DB.prepare(`DELETE FROM user_api_providers WHERE id = ? AND user_id = ?`).bind(id, uid).run();
  return c.json({ success: true });
});

app.post('/settings/api/providers/:id/test', async (c) => {
  const uid = c.get('uid') as string;
  const id = c.req.param('id');

  const provider = await c.env.DB.prepare(`SELECT * FROM user_api_providers WHERE id = ? AND user_id = ?`).bind(id, uid).first();
  if (!provider) return c.json({ error: 'not_found' }, 404);

  let apiKey = '';
  if (provider.encrypted_api_key && provider.api_key_iv && c.env.USER_SETTINGS_SECRET) {
    try {
      apiKey = await decryptApiKey(
        provider.encrypted_api_key as string,
        provider.api_key_iv as string,
        c.env.USER_SETTINGS_SECRET,
        `user_api_provider:${uid}`
      );
    } catch (e) {
      return c.json({ ok: false, error: 'decryption_failed' }, 400);
    }

    if (!apiKey) {
      return c.json({ error: 'missing_api_key', message: 'API key is not set.' }, 400);
    }
  }

  if (provider.provider_type === 'siliconflow_free') {
    return c.json({ ok: true });
  }

  if (!provider.base_url || provider.base_url === 'Default URL') {
    return c.json({ error: 'missing_base_url', message: 'Base URL is not set.' }, 400);
  }

  const validatedBaseUrl = validateExternalProviderBaseUrl(provider.base_url);
  if (!validatedBaseUrl) {
    return c.json({ error: 'invalid_url', message: 'Base URL must be a public HTTP(S) endpoint.' }, 400);
  }
  const testUrl = validatedBaseUrl + '/models';

  try {
    const headers: Record<string, string> = {};
    if (apiKey) {
      headers['Authorization'] = `Bearer ${apiKey}`;
    }

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 10000);

    const resp = await fetch(testUrl, {
      method: 'GET',
      headers,
      signal: controller.signal,
      redirect: 'manual'
    });

    clearTimeout(timeoutId);

    if (resp.status >= 300 && resp.status < 400) {
      const location = resp.headers.get('Location');
      return c.json({ error: 'redirect', message: `Base URL redirects. Please use the final API URL: ${location || 'unknown'}` }, 400);
    }

    if (resp.ok) {
      return c.json({ ok: true });
    } else {
      return c.json({ error: 'api_error', message: `Provider ${resp.status}` }, resp.status as any);
    }
  } catch (e: any) {
    return c.json({ error: 'unreachable', message: 'Provider unreachable' }, 502);
  }
});

app.post('/settings/api/providers/reorder', async (c) => {
  const uid = c.get('uid') as string;
  const body = await c.req.json();
  const { provider_ids } = body;
  if (!Array.isArray(provider_ids)) return c.json({ error: 'invalid_format' }, 400);

  const stmts = provider_ids.map((id, index) =>
    c.env.DB.prepare(`UPDATE user_api_providers SET priority = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?`).bind(index + 1, id, uid)
  );
  if (stmts.length > 0) {
    await c.env.DB.batch(stmts);
  }
  return c.json({ success: true });
});

// --- User Settings APIs (Public) ---


app.get('/settings/llm', async (c) => {
  const uid = c.get('uid') as string;
  const settings = await c.env.DB.prepare(`SELECT user_id, llm_source, llm_base_url, llm_model, encrypted_api_key, api_key_iv FROM user_llm_settings WHERE user_id = ?`).bind(uid).first();
  if (!settings) {
    return c.json({ llm_source: 'openai_compatible', llm_base_url: '', llm_model: '', has_api_key: false });
  }
  return c.json({
    llm_source: settings.llm_source,
    llm_base_url: settings.llm_base_url,
    llm_model: settings.llm_model,
    has_api_key: !!settings.encrypted_api_key,
  });
});

app.put('/settings/llm', async (c) => {
  const uid = c.get('uid') as string;
  const body = await c.req.json();
  const { llm_source, llm_base_url, llm_model, api_key, clear_api_key } = body;

  if (llm_source && !['openai_compatible', 'openaicompatible', 'openai', 'gemini', 'deepseek'].includes(llm_source)) {
    return c.json({ error: 'invalid_source' }, 400);
  }
  if (llm_base_url && !validateExternalProviderBaseUrl(llm_base_url)) {
    return c.json({ error: 'invalid_url' }, 400);
  }
  if (llm_model && llm_model.length > 255) return c.json({ error: 'model_too_long' }, 400);
  if (api_key && api_key.length > 2048) return c.json({ error: 'api_key_too_long' }, 400);

  const existing = await c.env.DB.prepare(`SELECT user_id, llm_source, llm_base_url, llm_model, encrypted_api_key, api_key_iv FROM user_llm_settings WHERE user_id = ?`).bind(uid).first();
  if (api_key === "") {
    return c.json({ error: 'invalid_api_key', message: 'Use clear_api_key to remove' }, 400);
  }

  let newEncryptedKey = existing?.encrypted_api_key || null;
  let newIv = existing?.api_key_iv || null;
  let newKeyVersion = existing?.api_key_key_version || 'v1';

  if (clear_api_key) {
    newEncryptedKey = null;
    newIv = null;
  } else if (api_key) {
    if (!c.env.USER_SETTINGS_SECRET) return c.json({ error: 'server_configuration_error', message: 'Missing secret' }, 500);
    const enc = await encryptApiKey(api_key, c.env.USER_SETTINGS_SECRET, `user_llm_settings:${uid}`);
    newEncryptedKey = enc.ciphertext;
    newIv = enc.iv;
    newKeyVersion = enc.keyVersion;
  }

  const finalSource = llm_source ?? existing?.llm_source ?? 'openai_compatible';
  const finalUrl = llm_base_url ?? existing?.llm_base_url ?? '';
  const finalModel = llm_model ?? existing?.llm_model ?? '';

  await c.env.DB.prepare(`
    INSERT INTO user_llm_settings (user_id, llm_source, llm_base_url, llm_model, encrypted_api_key, api_key_iv, api_key_key_version, updated_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
    ON CONFLICT(user_id) DO UPDATE SET
      llm_source = excluded.llm_source,
      llm_base_url = excluded.llm_base_url,
      llm_model = excluded.llm_model,
      encrypted_api_key = excluded.encrypted_api_key,
      api_key_iv = excluded.api_key_iv,
      api_key_key_version = excluded.api_key_key_version,
      updated_at = CURRENT_TIMESTAMP
  `).bind(uid, finalSource, finalUrl, finalModel, newEncryptedKey, newIv, newKeyVersion).run();

  return c.json({ success: true });
});

// --- Job APIs (Public) ---

app.get('/limits', async (c) => {
  const authHeader = c.req.header('Authorization');
  let uid: string | null = null;
  let ownerType = 'public';
  let retentionExempt = false;

  if (authHeader && authHeader.startsWith('Bearer ')) {
    const token = authHeader.split(' ')[1];
    try {
      const identity = await verifyFirebaseIdentity(token, c.env.FIREBASE_PROJECT_ID, c.env.AUTH_MODE || 'firebase', c.env);
      uid = identity.uid;
      retentionExempt = isServiceLimitExemptIdentity(identity.email, identity.emailVerified);
      if (retentionExempt) {
        await c.env.DB.prepare(`
          UPDATE jobs
          SET retention_exempt = 1, download_expires_at = NULL
          WHERE user_id = ?
            AND owner_type <> 'public'
            AND (retention_exempt <> 1 OR download_expires_at IS NOT NULL)
        `).bind(identity.uid).run();
      }
      ownerType = 'authenticated';
    } catch (e) {
      // ignore
    }
  }

  const isGuest = ownerType === 'public';
  const usageLimitExempt = !isGuest && retentionExempt;
  const { pdfMaxBytes: MAX_PDF_SIZE, jobsPerDay: MAX_JOBS_PER_DAY } = usageLimitsForScope(isGuest, usageLimitExempt);
  const limitScope = isGuest ? 'public' : 'authenticated';

  let subjectHash = '';
  if (isGuest) {
    const ip = c.req.header('cf-connecting-ip') || 'unknown';
    subjectHash = await sha256Hex(ip + securitySecret(c.env, 'rate-limit'));
  } else {
    subjectHash = uid || 'unknown';
  }

  const todayDate = new Date().toISOString().split('T')[0];
  const usageRecord = await c.env.DB.prepare(`SELECT jobs_created FROM usage_limits WHERE scope = ? AND subject_hash = ? AND day = ?`).bind(limitScope, subjectHash, todayDate).first();
  const jobsUsedToday = (usageRecord?.jobs_created as number) || 0;
  // Shared Free pool belongs to PDFTR and is independent of per-user daily jobs.
  // Reading must not reserve a request or interfere with BYOK translation.
  let freeSharedWeeklyRequests: WeeklyFreeState | {status:'unavailable'} | null = null;
  // A protected trial can have a separate configured budget while the public
  // route is still Ollama. Never advertise that test allowance to Free users.
  const publicGeminiActive = c.env.PUBLIC_FALLBACK_LLM_ENABLED === 'true'
    && isOpenAICompatibleProvider(c.env.PUBLIC_FALLBACK_LLM_SOURCE)
    && c.env.PUBLIC_FALLBACK_LLM_BASE_URL?.replace(/\/+$/, '') === GEMINI_PROXY_BASE_URL;
  if (publicGeminiActive && parseWeeklyLimit(c.env.PDFTR_FREE_WEEKLY_REQUEST_LIMIT)!==null) {
    try {
      freeSharedWeeklyRequests=await readGatewayWeeklyUsage(c.env,c.req.raw.signal);
    } catch {
      freeSharedWeeklyRequests={status:'unavailable'};
    }
  }

  return c.json({
    scope: limitScope,
    pdf_max_bytes: MAX_PDF_SIZE,
    jobs_per_day: MAX_JOBS_PER_DAY,
    jobs_used_today: jobsUsedToday,
    jobs_remaining_today: MAX_JOBS_PER_DAY === null ? null : Math.max(0, MAX_JOBS_PER_DAY - jobsUsedToday),
    free_shared_weekly_requests: freeSharedWeeklyRequests,
    usage_limit_exempt: usageLimitExempt,
    retention_days: retentionDaysForScope(isGuest, retentionExempt),
    retention_exempt: retentionExempt,
    public_job_expiry_hours: 24
  });
});

app.post('/jobs', async (c) => {
  try {
    const authHeader = c.req.header('Authorization');
    let uid: string | null = null;
    let ownerType = 'public';
    let retentionExempt = false;

    if (authHeader && authHeader.startsWith('Bearer ')) {
      const token = authHeader.split(' ')[1];
      try {
        const identity = await verifyFirebaseIdentity(token, c.env.FIREBASE_PROJECT_ID, c.env.AUTH_MODE || 'firebase', c.env);
        uid = identity.uid;
        retentionExempt = isServiceLimitExemptIdentity(identity.email, identity.emailVerified);
        ownerType = 'firebase';
      } catch (e) {
        return c.json({ error: 'Unauthorized' }, 401);
      }
    }

    const id = crypto.randomUUID()
    const formData = await c.req.formData()
    const file = formData.get('pdf') as unknown as File
    if (!file) return c.json({ error: 'No pdf file' }, 400)

    let receipt = '';
    let publicReceiptHash = null;
    let publicClientHash = null;
    let publicIpHash = null;
    let publicExpiresAt = null;
    let fileSizeBytes = file.size;
    let turnstileVerified = 0;

    let llm_source = 'openai_compatible';
    let llm_base_url = '';
    let llm_model = '';
    let encrypted_api_key_snapshot = null;
    let api_key_snapshot_iv = null;
    let api_key_key_version = null;
    let llm_credential_mode = 'none';

    const apiKey = formData.get('api_key') as string;
    const saveApiKey = formData.get('save_api_key_to_settings') === 'true';
    const rawTargetLanguage = formData.get('target_language');
    const targetLanguage = typeof rawTargetLanguage === 'string' && SUPPORTED_TARGET_LANGUAGES.has(rawTargetLanguage)
      ? rawTargetLanguage
      : 'ja';

    const isGuest = ownerType === 'public';
    const usageLimitExempt = !isGuest && retentionExempt;
    const { pdfMaxBytes: MAX_PDF_SIZE, jobsPerDay: MAX_JOBS_PER_DAY } = usageLimitsForScope(isGuest, usageLimitExempt);
    const limitScope = isGuest ? 'public' : 'authenticated';

    if (MAX_PDF_SIZE !== null && file.size > MAX_PDF_SIZE) {
      return c.json({
        error: 'file_too_large',
        message: isGuest ? "PDF file is too large. Guest users can upload up to 5 MiB." : "PDF file is too large. Logged-in users can upload up to 20 MiB."
      }, 413);
    }

    const headerBytes = new Uint8Array(await file.slice(0, 1024).arrayBuffer());
    const pdfSignature = new TextEncoder().encode('%PDF-');
    let hasPdfSignature = false;
    for (let i = 0; i <= headerBytes.length - pdfSignature.length; i++) {
      let matches = true;
      for (let j = 0; j < pdfSignature.length; j++) {
        if (headerBytes[i + j] !== pdfSignature[j]) {
          matches = false;
          break;
        }
      }
      if (matches) {
        hasPdfSignature = true;
        break;
      }
    }
    if (!hasPdfSignature) {
      return c.json({ error: 'invalid_pdf', message: 'The uploaded file is not a valid PDF.' }, 400);
    }

    const ip = c.req.header('cf-connecting-ip') || 'unknown';
    let subjectHash = '';
    if (isGuest) {
      subjectHash = await sha256Hex(ip + securitySecret(c.env, 'rate-limit'));
    } else {
      subjectHash = uid || 'unknown';
    }

    const todayDate = new Date().toISOString().split('T')[0];
    const usageRecord = await c.env.DB.prepare(`SELECT jobs_created FROM usage_limits WHERE scope = ? AND subject_hash = ? AND day = ?`).bind(limitScope, subjectHash, todayDate).first();
    const jobsUsedToday = (usageRecord?.jobs_created as number) || 0;

    if (MAX_JOBS_PER_DAY !== null && jobsUsedToday >= MAX_JOBS_PER_DAY) {
      return c.json({
        error: 'rate_limit_exceeded',
        message: `Daily job limit exceeded. ${isGuest ? 'Guest' : 'Logged-in'} users can create up to ${MAX_JOBS_PER_DAY} jobs per day.`,
        limit: MAX_JOBS_PER_DAY,
        remaining: 0,
        reset_hint: "Resets daily."
      }, 429);
    }

    if (ownerType === 'public') {
      if (saveApiKey) {
        return c.json({ error: 'Sign in to save API key to settings.' }, 400);
      }

      const turnstileToken = formData.get('turnstile') as string;
      const verified = await verifyTurnstile(turnstileToken, c.env.TURNSTILE_SECRET_KEY, c.env.TURNSTILE_TEST_BYPASS);
      if (!verified) return c.json({ error: 'turnstile_failed', message: 'Turnstile verification failed' }, 403);
      turnstileVerified = 1;

      publicIpHash = subjectHash;
      if (!await checkRateLimit(c.env.DB, `ip:${publicIpHash}`, 3, 24 * 60 * 60 * 1000)) {
         return c.json({ error: 'rate_limited', message: 'Too many requests from this IP' }, 429);
      }

      const rawClientId = formData.get('client_id');
      const clientId = typeof rawClientId === 'string' && rawClientId.trim()
        ? rawClientId.trim().slice(0, 256)
        : `ip:${publicIpHash}`;
      publicClientHash = await sha256Hex(clientId + securitySecret(c.env, 'rate-limit'));
      if (!await checkRateLimit(c.env.DB, `client:${publicClientHash}`, 1, 24 * 60 * 60 * 1000)) {
         return c.json({ error: 'rate_limited', message: 'Too many requests from this client' }, 429);
      }

      receipt = crypto.randomUUID();
      publicReceiptHash = await hmacSha256Hex(securitySecret(c.env, 'receipt'), receipt);

      const now = new Date();
      publicExpiresAt = new Date(now.getTime() + 24 * 60 * 60 * 1000).toISOString();
    }


    let providersToSnapshot: any[] = [];

    if (apiKey) {
      llm_credential_mode = 'request_once';
      // User provided a one-off API key. It must always be encrypted at rest.
      if (!c.env.USER_SETTINGS_SECRET) {
        return c.json({ error: 'server_encryption_not_configured' }, 503);
      }
      let snapshotEncKey = null;
      let snapshotIv = null;
      let snapshotKeyVersion = 'v1';
      let savedEncKey = null;
      let savedIv = null;
      let savedKeyVersion = 'v1';
      let legacyEncKey = null;
      let legacyIv = null;
      let legacyKeyVersion = 'v1';

      if (c.env.USER_SETTINGS_SECRET) {
        try {
          const snapshotEnc = await encryptApiKey(apiKey, c.env.USER_SETTINGS_SECRET, `job_api_provider:${id}`);
          snapshotEncKey = snapshotEnc.ciphertext;
          snapshotIv = snapshotEnc.iv;
          snapshotKeyVersion = snapshotEnc.keyVersion;

          const savedEnc = await encryptApiKey(apiKey, c.env.USER_SETTINGS_SECRET, `user_api_provider:${uid || 'public_user'}`);
          savedEncKey = savedEnc.ciphertext;
          savedIv = savedEnc.iv;
          savedKeyVersion = savedEnc.keyVersion;

          const legacyEnc = await encryptApiKey(apiKey, c.env.USER_SETTINGS_SECRET, `job_llm_snapshot:${id}`);
          legacyEncKey = legacyEnc.ciphertext;
          legacyIv = legacyEnc.iv;
          legacyKeyVersion = legacyEnc.keyVersion;
        } catch (e) {
          return c.json({ error: 'internal_error', message: 'Failed to encrypt API key' }, 500);
        }
      }

      // Reuse the user's first configured endpoint, or the server's public endpoint
      // for guest one-off credentials. An API key without an endpoint/model is unusable.
      let source = 'openai_compatible';
      let baseUrl = '';
      let model = '';
      if (ownerType === 'firebase' && uid) {
          const existing = (await ensureUserProviders(c.env, uid)) as any[];
          if (existing.length > 0) {
              source = existing[0].provider_type;
              baseUrl = existing[0].base_url;
              model = existing[0].model;
          }
      } else {
          source = c.env.PUBLIC_FALLBACK_LLM_SOURCE || source;
          baseUrl = c.env.PUBLIC_FALLBACK_LLM_BASE_URL || '';
          model = c.env.PUBLIC_FALLBACK_LLM_MODEL || '';
      }
      if (source !== 'siliconflow_free' && (!baseUrl || !model)) {
        return c.json({ error: 'llm_endpoint_not_configured', message: 'No API endpoint/model is configured for this one-off key.' }, 503);
      }

      providersToSnapshot.push({
        display_name: 'Custom',
        provider_type: source,
        base_url: baseUrl,
        model: model,
        encrypted_api_key: snapshotEncKey,
        api_key_iv: snapshotIv,
        api_key_key_version: snapshotKeyVersion,
        legacy_encrypted_api_key: legacyEncKey,
        legacy_api_key_iv: legacyIv,
        legacy_api_key_key_version: legacyKeyVersion,
            priority: 1,
            timeout_seconds: null,
            reasoning_effort: null
      });

      if (ownerType === 'firebase' && saveApiKey && c.env.USER_SETTINGS_SECRET) {
        try {
          const existingCount = (await c.env.DB.prepare(`SELECT COUNT(*) as c FROM user_api_providers WHERE user_id = ?`).bind(uid).first())?.c as number || 0;
          await c.env.DB.prepare(`
            INSERT INTO user_api_providers (id, user_id, display_name, provider_type, base_url, model, encrypted_api_key, api_key_iv, api_key_key_version, priority, enabled)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
          `).bind(crypto.randomUUID(), uid, 'Saved Provider', source, baseUrl, model, savedEncKey, savedIv, savedKeyVersion, existingCount + 1, 1).run();
        } catch (e) {
          console.error("Failed to save api key to settings", e);
        }
      }
    } else {
      if (ownerType === 'firebase' && uid) {
        const providers = await ensureUserProviders(c.env, uid);
        const enabledProviders = providers.filter((p: any) => p.enabled === 1);
        if (enabledProviders.length === 0) {
          const fallbackSnapshots = await buildPublicFallbackSnapshots(c.env, id);
          if (!fallbackSnapshots) {
            return c.json({ error: 'Public fallback LLM is not configured.' }, 503);
          }
          llm_credential_mode = 'free_fallback';
          providersToSnapshot.push(...fallbackSnapshots);
        } else {
          llm_credential_mode = 'user_settings';

        // Re-encrypt api keys for job snapshot
        for (const p of enabledProviders as any[]) {
            let encKey = p.encrypted_api_key;
            let iv = p.api_key_iv;
            let keyVersion = p.api_key_key_version;
            let legacyEncKey = p.encrypted_api_key;
            let legacyIv = p.api_key_iv;
            let legacyKeyVersion = p.api_key_key_version;

            if (p.encrypted_api_key && p.api_key_iv && c.env.USER_SETTINGS_SECRET) {
                try {
                  const plainKey = await decryptApiKey(
                    p.encrypted_api_key,
                    p.api_key_iv,
                    c.env.USER_SETTINGS_SECRET,
                    `user_api_provider:${uid}`
                  );
                  const reEncrypted = await encryptApiKey(
                    plainKey,
                    c.env.USER_SETTINGS_SECRET,
                    `job_api_provider:${id}`
                  );
                  encKey = reEncrypted.ciphertext;
                  iv = reEncrypted.iv;
                  keyVersion = reEncrypted.keyVersion;

                  const legacyEncrypted = await encryptApiKey(
                    plainKey,
                    c.env.USER_SETTINGS_SECRET,
                    `job_llm_snapshot:${id}`
                  );
                  legacyEncKey = legacyEncrypted.ciphertext;
                  legacyIv = legacyEncrypted.iv;
                  legacyKeyVersion = legacyEncrypted.keyVersion;
                } catch (e) {
                  console.error("Failed to re-encrypt api key for snapshot", e);
                  return c.json({ error: 'internal_error', message: 'Failed to snapshot settings' }, 500);
                }
            }

            providersToSnapshot.push({
                display_name: p.display_name,
                provider_type: p.provider_type,
                base_url: p.base_url,
                model: p.model,
                encrypted_api_key: encKey,
                api_key_iv: iv,
                api_key_key_version: keyVersion,
                legacy_encrypted_api_key: legacyEncKey,
                legacy_api_key_iv: legacyIv,
                legacy_api_key_key_version: legacyKeyVersion,
                priority: p.priority,
                timeout_seconds: p.timeout_seconds,
                reasoning_effort: p.reasoning_effort
            });
        }
        }
      } else {
        const fallbackSnapshots = await buildPublicFallbackSnapshots(c.env, id);
        if (!fallbackSnapshots) {
          return c.json({ error: 'Public fallback LLM is not configured.' }, 503);
        }
        llm_credential_mode = 'free_fallback';
        providersToSnapshot.push(...fallbackSnapshots);
      }
    }

    if (providersToSnapshot.length > 0) {
        const first = providersToSnapshot[0];
        llm_source = first.provider_type;
        llm_base_url = first.base_url;
        llm_model = first.model;
        encrypted_api_key_snapshot = first.legacy_encrypted_api_key;
        api_key_snapshot_iv = first.legacy_api_key_iv;
        api_key_key_version = first.legacy_api_key_key_version;
    }

    // 1. Insert to D1
    await c.env.DB.prepare(
      `INSERT INTO jobs (
        id, user_id, original_filename, status,
        llm_source, llm_base_url, llm_model,
        encrypted_api_key_snapshot, api_key_snapshot_iv, api_key_key_version,
        owner_type, public_receipt_hash, public_client_hash, public_ip_hash,
        public_expires_at, file_size_bytes, turnstile_verified, llm_credential_mode, target_language, retention_exempt
      ) VALUES (?, ?, ?, 'uploading', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
    ).bind(
      id, uid || 'public_user', file.name,
      llm_source, llm_base_url, llm_model,
      encrypted_api_key_snapshot, api_key_snapshot_iv, api_key_key_version,
      ownerType, publicReceiptHash, publicClientHash, publicIpHash,
      publicExpiresAt, fileSizeBytes, turnstileVerified, llm_credential_mode, targetLanguage, retentionExempt ? 1 : 0
    ).run()

    // Insert into job_api_provider_snapshots
    if (providersToSnapshot.length > 0) {
        const stmts = providersToSnapshot.map(p =>
            c.env.DB.prepare(`
                INSERT INTO job_api_provider_snapshots (id, job_id, display_name, provider_type, base_url, model, encrypted_api_key, api_key_iv, api_key_key_version, priority, timeout_seconds, reasoning_effort)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            `).bind(crypto.randomUUID(), id, p.display_name, p.provider_type, p.base_url, p.model, p.encrypted_api_key, p.api_key_iv, p.api_key_key_version, p.priority, p.timeout_seconds ?? null, p.reasoning_effort ?? null)
        );
        await c.env.DB.batch(stmts);
    }

    // Reserve/record daily usage atomically. Exempt users are still metered for observability,
    // but the row update has no daily-count ceiling.
    const quotaReservation = MAX_JOBS_PER_DAY === null
      ? await c.env.DB.prepare(
          `INSERT INTO usage_limits (scope, subject_hash, day, jobs_created, bytes_uploaded, updated_at)
           VALUES (?, ?, ?, 1, ?, CURRENT_TIMESTAMP)
           ON CONFLICT(scope, subject_hash, day) DO UPDATE SET
             jobs_created = usage_limits.jobs_created + 1,
             bytes_uploaded = usage_limits.bytes_uploaded + excluded.bytes_uploaded,
             updated_at = CURRENT_TIMESTAMP`
        ).bind(limitScope, subjectHash, todayDate, fileSizeBytes).run()
      : await c.env.DB.prepare(
          `INSERT INTO usage_limits (scope, subject_hash, day, jobs_created, bytes_uploaded, updated_at)
           VALUES (?, ?, ?, 1, ?, CURRENT_TIMESTAMP)
           ON CONFLICT(scope, subject_hash, day) DO UPDATE SET
             jobs_created = usage_limits.jobs_created + 1,
             bytes_uploaded = usage_limits.bytes_uploaded + excluded.bytes_uploaded,
             updated_at = CURRENT_TIMESTAMP
           WHERE usage_limits.jobs_created < ?`
        ).bind(limitScope, subjectHash, todayDate, fileSizeBytes, MAX_JOBS_PER_DAY).run();

    if (quotaReservation.meta.changes !== 1) {
      await c.env.DB.batch([
        c.env.DB.prepare(`DELETE FROM job_api_provider_snapshots WHERE job_id = ?`).bind(id),
        c.env.DB.prepare(`DELETE FROM jobs WHERE id = ?`).bind(id),
      ]);
      return c.json({
        error: 'rate_limit_exceeded',
        message: `Daily job limit exceeded. ${isGuest ? 'Guest' : 'Logged-in'} users can create up to ${MAX_JOBS_PER_DAY} jobs per day.`,
        limit: MAX_JOBS_PER_DAY,
        remaining: 0,
        reset_hint: 'Resets daily.'
      }, 429);
    }

    console.log("POST /jobs: created job", id, "owner_type:", ownerType)


    // 2. Stream to PC Private API
    console.log("POST /jobs: forwarding input to private API", `/internal/files/${id}/input`)
    let uploadStatus = 502;
    let privateBody = "";
    try {
      const resp = await fetchPrivateApi(c.env, `/internal/files/${id}/input`, {
        method: 'PUT',
        body: file.stream(),
        // @ts-ignore
        duplex: 'half'
      });
      uploadStatus = resp.status;
      if (uploadStatus !== 200) privateBody = await resp.text().catch(() => "");
    } catch (err) {
      console.error("POST /jobs: private upload interrupted", err);
    }

    // Only a confirmed complete upload can become claimable. A deletion
    // tombstone wins the race against both success and failure of the PUT.
    const queued = uploadStatus === 200 && (await c.env.DB.prepare(
      `UPDATE jobs SET status='queued', progress_phase='queued'
        WHERE id=? AND status='uploading' AND deleted_at IS NULL`
    ).bind(id).run()).meta.changes === 1;
    if (!queued) {
      await c.env.DB.batch([
        c.env.DB.prepare(`UPDATE jobs SET status='deleting', progress_phase='deleting', error_message='Upload failed'
          WHERE id=? AND status='uploading' AND deleted_at IS NULL`).bind(id),
        c.env.DB.prepare(`
          UPDATE usage_limits
          SET jobs_created = MAX(0, jobs_created - 1),
              bytes_uploaded = MAX(0, bytes_uploaded - ?),
              updated_at = CURRENT_TIMESTAMP
          WHERE scope = ? AND subject_hash = ? AND day = ?
        `).bind(fileSizeBytes, limitScope, subjectHash, todayDate),
      ]);
      try {
        const cleanup = await fetchPrivateApi(c.env, `/internal/files/${id}/delete`, { method: 'POST' });
        if (cleanup.status === 200) {
          await c.env.DB.prepare(`UPDATE jobs SET status='deleted', progress_phase='deleted', deleted_at=datetime('now')
            WHERE id=? AND status='deleting' AND deleted_at IS NULL`).bind(id).run();
        }
      } catch (cleanupError) {
        console.error("POST /jobs: failed to clean partial upload", cleanupError);
      }
      if (uploadStatus === 200) return c.json({error:'upload_cancelled'}, 409);
      return c.json({ error: 'private_api_upload_failed', status: uploadStatus, body: privateBody }, 502);
    }

    if (ownerType === 'public') {
      c.executionCtx.waitUntil(
        fetchPrivateApi(c.env, '/internal/wake', { method: 'POST' })
          .then(res => res.text())
          .then(text => console.log('POST /internal/wake response:', text))
          .catch(err => console.error('Failed to wake pc-api:', err))
      );
      return c.json({ id, status: 'queued', receipt })
    }
    c.executionCtx.waitUntil(
      fetchPrivateApi(c.env, '/internal/wake', { method: 'POST' })
        .then(res => res.text())
        .then(text => console.log('POST /internal/wake response:', text))
        .catch(err => console.error('Failed to wake pc-api:', err))
    );
    return c.json({ id, status: 'queued' })
  } catch (err) {
    console.error("POST /jobs failed", err);
    return c.json({
      error: "internal_error",
      message: err instanceof Error ? err.message : String(err),
    }, 500);
  }
})


app.delete('/jobs/:id', authMiddleware, async (c) => {
  const uid = c.get('uid') as string;
  const id = c.req.param('id');
  const job = await c.env.DB.prepare(`SELECT id FROM jobs WHERE id = ? AND user_id = ? AND deleted_at IS NULL`).bind(id, uid).first();
  if (!job) return c.json({ error: 'Not found' }, 404);

  // Prevent the agent claiming another queued job while files are being
  // deleted. Preserve the tombstone when the PC has a still-running writer.
  await c.env.DB.prepare(`UPDATE jobs SET status='deleting', progress_phase='deleting'
    WHERE id=? AND user_id=? AND deleted_at IS NULL AND status <> 'deleting'`).bind(id,uid).run();
  try {
    const cleanupResp = await fetchPrivateApi(c.env, `/internal/files/${id}/delete`, { method: 'POST' });
    if (cleanupResp.status === 409) {
      return c.json({ status: 'deleting', message: 'Waiting for active translation to stop' }, 202);
    }
    if (cleanupResp.status !== 200) {
      return c.json({ error: 'storage_cleanup_failed', status: 'deleting' }, 502);
    }
  } catch (err) {
    console.error("DELETE /jobs/:id storage cleanup failed", err);
    return c.json({ error: 'storage_cleanup_failed', status: 'deleting' }, 502);
  }

  await c.env.DB.prepare(`UPDATE jobs SET status='deleted', deleted_at=datetime('now') WHERE id=? AND user_id=? AND status='deleting'`).bind(id,uid).run();
  return c.json({ success: true });
});

app.delete('/public/jobs/:id', async (c) => {
  const id = c.req.param('id');
  const receipt = c.req.query('receipt');
  if (!receipt) return c.json({ error: 'Missing receipt' }, 403);

  const { job, usedHash } = await getPublicJobByReceipt(c.env, id, receipt, 'id, created_at, download_expires_at');
  if (!job) return c.json({ error: 'Not found or invalid receipt' }, 403);

  await c.env.DB.prepare(`UPDATE jobs SET status='deleting', progress_phase='deleting'
    WHERE id=? AND owner_type='public' AND public_receipt_hash=? AND deleted_at IS NULL AND status <> 'deleting'`).bind(id,usedHash).run();
  try {
    const cleanupResp = await fetchPrivateApi(c.env, `/internal/files/${id}/delete`, { method: 'POST' });
    if (cleanupResp.status === 409) {
      return c.json({ status: 'deleting', message: 'Waiting for active translation to stop' }, 202);
    }
    if (cleanupResp.status !== 200) {
      return c.json({ error: 'storage_cleanup_failed', status: 'deleting' }, 502);
    }
  } catch (err) {
    console.error("DELETE /public/jobs/:id storage cleanup failed", err);
    return c.json({ error: 'storage_cleanup_failed', status: 'deleting' }, 502);
  }

  await c.env.DB.prepare(`UPDATE jobs SET status='deleted', deleted_at=datetime('now')
    WHERE id=? AND owner_type='public' AND public_receipt_hash=? AND status='deleting'`).bind(id,usedHash).run();
  return c.json({ success: true });
});

app.get('/jobs', authMiddleware, async (c) => {
  const uid = c.get('uid') as string
  const retentionExempt = c.get('retentionExempt') as boolean
  const historyCutoff = retentionExempt ? '' : " AND created_at >= datetime('now', '-7 days')"
  const { results } = await c.env.DB.prepare(
    `SELECT id, user_id, original_filename, status, error_message, file_size_bytes, turnstile_verified, created_at, started_at, finished_at, download_expires_at, owner_type, llm_source, llm_model, llm_credential_mode, progress_percent, progress_phase, progress_message, log_tail, execution_metadata, active_provider_name FROM jobs WHERE user_id = ? AND deleted_at IS NULL${historyCutoff} ORDER BY created_at DESC`
  ).bind(uid).all()

  const resultsWithTokens = await Promise.all(results.map(async (job: any) => ({
    ...job,
    view_token: await hmacSha256Hex(
      securitySecret(c.env, 'pdf-view'),
      pdfViewTokenMessage(job.id, job.download_expires_at as string | null, retentionExempt),
    )
  })))
  return c.json(resultsWithTokens)
})

app.get('/jobs/:id', authMiddleware, async (c) => {
  const uid = c.get('uid') as string
  const id = c.req.param('id')
  const job = await c.env.DB.prepare(`SELECT id, user_id, original_filename, status, error_message, file_size_bytes, turnstile_verified, created_at, started_at, finished_at, download_expires_at, owner_type, llm_source, llm_model, llm_credential_mode, progress_percent, progress_phase, progress_message, log_tail, execution_metadata, active_provider_name FROM jobs WHERE id = ? AND user_id = ? AND deleted_at IS NULL`).bind(id, uid).first()
  if (!job) return c.json({ error: 'Not found' }, 404)

  const retentionExempt = c.get('retentionExempt') as boolean
  const view_token = await hmacSha256Hex(
    securitySecret(c.env, 'pdf-view'),
    pdfViewTokenMessage(job.id as string, job.download_expires_at as string | null, retentionExempt),
  )
  if (job && typeof job.execution_metadata === 'string') { try { job.execution_metadata = JSON.parse(job.execution_metadata); } catch(e) { job.execution_metadata = null; } }
  return c.json({ ...job, view_token })
})

app.get('/jobs/:id/attempts', authMiddleware, async (c) => {
  const uid = c.get('uid') as string
  const id = c.req.param('id')
  const job = await c.env.DB.prepare(`SELECT id FROM jobs WHERE id = ? AND user_id = ? AND deleted_at IS NULL`).bind(id, uid).first()
  if (!job) return c.json({ error: 'Not found' }, 404)

  const attempts = await c.env.DB.prepare(`SELECT display_name, model, provider_type, total_requests, success_count, failure_count, last_http_status, last_error, rate_limit_count FROM job_api_provider_snapshots WHERE job_id = ? ORDER BY priority ASC`).bind(id).all()
  return c.json(attempts.results)
})

app.get('/jobs/:id/log', authMiddleware, async (c) => {
  const uid = c.get('uid') as string
  const id = c.req.param('id')
  const job = await c.env.DB.prepare(`SELECT id, user_id, original_filename, status, error_message, file_size_bytes, turnstile_verified, created_at, started_at, finished_at, download_expires_at, owner_type, llm_source, llm_model, llm_credential_mode, progress_percent, progress_phase, progress_message, log_tail, execution_metadata, active_provider_name FROM jobs WHERE id = ? AND user_id = ? AND deleted_at IS NULL`).bind(id, uid).first()
  if (!job) return c.json({ error: 'Not found' }, 404)

  const offset = c.req.query('offset') || '0'
  const limit = c.req.query('limit') || '65536'

  const resp = await fetchPrivateApi(c.env, `/internal/jobs/${id}/log?offset=${offset}&limit=${limit}`)
  if (resp.ok) {
    const data = await resp.json()
    return c.json(data)
  }
  return c.json({ data: '', next_offset: parseInt(offset) })
})

app.get('/jobs/:id/download', authMiddleware, async (c) => {
  const uid = c.get('uid') as string
  const id = c.req.param('id')
  const job = await c.env.DB.prepare(`SELECT id, user_id, original_filename, status, error_message, file_size_bytes, turnstile_verified, created_at, started_at, finished_at, download_expires_at, owner_type, llm_source, llm_model, llm_credential_mode, progress_percent, progress_phase, progress_message, log_tail, execution_metadata, active_provider_name FROM jobs WHERE id = ? AND user_id = ? AND deleted_at IS NULL`).bind(id, uid).first()
  if (!job) return c.json({ error: 'Not found' }, 404)
  if (job.status !== 'completed' && job.status !== 'succeeded') return c.json({ error: 'Not ready' }, 409)

  const retentionExempt = c.get('retentionExempt') as boolean
  if (isExpiredAt(job.download_expires_at as string | null, retentionExempt)) {
    return c.json({ error: 'Download expired' }, 410)
  }

  const type = c.req.query('type') || 'zip';
  const filename = job.original_filename || 'translated';
  const resp = await fetchPrivateApi(c.env, `/internal/jobs/${id}/download?filename=${encodeURIComponent(filename as string)}&type=${encodeURIComponent(type)}`)
  if (!resp.ok) {
    return c.json({ error: 'Private API error' }, resp.status as any)
  }
  return new Response(resp.body, {
    status: resp.status,
    headers: resp.headers
  })
})



async function getPublicJobByReceipt(env: Env, id: string, receipt: string, selectFields: string) {
  const publicReceiptHash = await hmacSha256Hex(securitySecret(env, 'receipt'), receipt);
  const job = await env.DB.prepare(`
    SELECT ${selectFields}
    FROM jobs
    WHERE id = ?
      AND owner_type = 'public'
      AND public_receipt_hash = ?
      AND deleted_at IS NULL
      AND public_expires_at IS NOT NULL
      AND julianday(public_expires_at) > julianday('now')
  `).bind(id, publicReceiptHash).first();
  return { job, usedHash: publicReceiptHash };
}

app.get('/public/jobs/:id', async (c) => {
  const id = c.req.param('id')
  const receipt = c.req.query('receipt')
  if (!receipt) return c.json({ error: 'Missing receipt' }, 403)

  const { job } = await getPublicJobByReceipt(c.env, id, receipt, 'id, user_id, original_filename, status, error_message, file_size_bytes, turnstile_verified, created_at, started_at, finished_at, download_expires_at, owner_type, llm_source, llm_model, llm_credential_mode, progress_percent, progress_phase, progress_message, log_tail, execution_metadata, active_provider_name')
  if (!job) return c.json({ error: 'Not found or invalid receipt' }, 403)
  if (job && typeof job.execution_metadata === 'string') { try { job.execution_metadata = JSON.parse(job.execution_metadata); } catch(e) { job.execution_metadata = null; } }
  return c.json(job)
})

app.get('/public/jobs/:id/attempts', async (c) => {
  const id = c.req.param('id')
  const receipt = c.req.query('receipt')
  if (!receipt) return c.json({ error: 'Missing receipt' }, 403)

  const { job } = await getPublicJobByReceipt(c.env, id, receipt, 'id')
  if (!job) return c.json({ error: 'Not found or invalid receipt' }, 403)

  const attempts = await c.env.DB.prepare(`SELECT display_name, model, provider_type, total_requests, success_count, failure_count, last_http_status, last_error, rate_limit_count FROM job_api_provider_snapshots WHERE job_id = ? ORDER BY priority ASC`).bind(id).all()
  return c.json(attempts.results)
})

app.get('/public/jobs/:id/log', async (c) => {
  const id = c.req.param('id')
  const receipt = c.req.query('receipt')
  if (!receipt) return c.json({ error: 'Missing receipt' }, 403)

  const { job } = await getPublicJobByReceipt(c.env, id, receipt, 'id, user_id, original_filename, status, error_message, file_size_bytes, turnstile_verified, created_at, started_at, finished_at, download_expires_at, owner_type, llm_source, llm_model, llm_credential_mode, progress_percent, progress_phase, progress_message, log_tail, execution_metadata, active_provider_name')
  if (!job) return c.json({ error: 'Not found or invalid receipt' }, 403)

  const offset = c.req.query('offset') || '0'
  const limit = c.req.query('limit') || '65536'

  const resp = await fetchPrivateApi(c.env, `/internal/jobs/${id}/log?offset=${offset}&limit=${limit}`)
  if (resp.ok) {
    const data = await resp.json()
    return c.json(data)
  }
  return c.json({ data: '', next_offset: parseInt(offset) })
})

app.get('/public/jobs/:id/download', async (c) => {
  const id = c.req.param('id')
  const receipt = c.req.query('receipt')
  if (!receipt) return c.json({ error: 'Missing receipt' }, 403)

  const { job } = await getPublicJobByReceipt(c.env, id, receipt, 'id, user_id, original_filename, status, error_message, file_size_bytes, turnstile_verified, created_at, started_at, finished_at, download_expires_at, owner_type, llm_source, llm_model, llm_credential_mode, progress_percent, progress_phase, progress_message, log_tail, execution_metadata, active_provider_name')
  if (!job) return c.json({ error: 'Not found or invalid receipt' }, 403)
  if (job.status !== 'completed' && job.status !== 'succeeded') return c.json({ error: 'Not ready' }, 409)

  if (job.download_expires_at) {
    const expiresAt = new Date(job.download_expires_at as string).getTime();
    if (Date.now() > expiresAt) {
      return c.json({ error: 'Download expired' }, 410)
    }
  }

  const type = c.req.query('type') || 'zip';
  const filename = job.original_filename || 'translated';
  const resp = await fetchPrivateApi(c.env, `/internal/jobs/${id}/download?filename=${encodeURIComponent(filename as string)}&type=${encodeURIComponent(type)}`)
  if (!resp.ok) {
    return c.json({ error: 'Private API error' }, resp.status as any)
  }
  return new Response(resp.body, {
    status: resp.status,
    headers: resp.headers
  })
})

function sanitizePdfFilename(name: string, fallback: string): string {
  const cleaned = name
    .normalize("NFC")
    .replace(/[/\\?%*:|"<>]/g, "_")
    .replace(/[\r\n\u0000]/g, "")
    .trim();

  const safe = cleaned || fallback;
  return safe.slice(0, 160);
}

function encodeRFC5987ValueChars(str: string): string {
  return encodeURIComponent(str)
    .replace(/['()]/g, escape)
    .replace(/\*/g, "%2A");
}

function contentDisposition(
  disposition: "inline" | "attachment",
  filename: string,
): string {
  const fallback = filename.replace(/[^\x20-\x7E]/g, "_").replace(/"/g, "_");
  return `${disposition}; filename="${fallback}"; filename*=UTF-8''${encodeRFC5987ValueChars(filename)}`;
}

app.get('/jobs/:id/files/:kind', async (c) => {
  const id = c.req.param('id')
  const kindParam = c.req.param('kind')

  const kind = kindParam.endsWith('.pdf') ? kindParam.replace('.pdf', '') : kindParam;
  if (kind !== 'translated' && kind !== 'bilingual') {
    return c.json({ error: 'Invalid file kind' }, 400);
  }

  const receipt = c.req.query('receipt')
  const download = c.req.query('download') === '1'

  if (!receipt) return c.json({ error: 'Missing receipt' }, 401)

  const job = await c.env.DB.prepare(`SELECT id, user_id, original_filename, status, error_message, file_size_bytes, turnstile_verified, created_at, started_at, finished_at, download_expires_at, public_expires_at, owner_type, public_receipt_hash, retention_exempt FROM jobs WHERE id = ? AND deleted_at IS NULL`).bind(id).first()
  if (!job) return c.json({ error: 'Not found' }, 404)

  let valid = false;
  let retentionExemptToken = false;
  if (job.owner_type === 'public') {
    const publicExpiresAt = typeof job.public_expires_at === 'string' ? Date.parse(job.public_expires_at) : NaN;
    if (!Number.isFinite(publicExpiresAt) || Date.now() >= publicExpiresAt) {
      return c.json({ error: 'Public job expired' }, 410);
    }
    const publicReceiptHash = await hmacSha256Hex(securitySecret(c.env, 'receipt'), receipt);
    valid = timingSafeEqual(job.public_receipt_hash, publicReceiptHash);
  } else if (job.owner_type === 'user' || job.owner_type === 'firebase') {
    const normalReceiptHash = await hmacSha256Hex(
      securitySecret(c.env, 'pdf-view'),
      pdfViewTokenMessage(job.id as string, job.download_expires_at as string | null, false),
    );
    if (job.retention_exempt === 1) {
      const exemptReceiptHash = await hmacSha256Hex(
        securitySecret(c.env, 'pdf-view'),
        pdfViewTokenMessage(job.id as string, job.download_expires_at as string | null, true),
      );
      retentionExemptToken = timingSafeEqual(receipt, exemptReceiptHash);
    }
    valid = retentionExemptToken || timingSafeEqual(receipt, normalReceiptHash);
  }

  if (!valid) return c.json({ error: 'Unauthorized' }, 401)

  if (job.status !== 'completed' && job.status !== 'succeeded') return c.json({ error: 'Not ready' }, 404)

  if (isExpiredAt(job.download_expires_at as string | null, retentionExemptToken)) {
    return c.json({ error: 'Download expired' }, 410)
  }

  let type = '';
  if (kind === 'translated') type = 'mono';
  else if (kind === 'bilingual') type = 'dual';
  else return c.json({ error: 'Invalid kind' }, 400)

  const originalName = (job.original_filename as string) || 'document';
  const baseName = originalName.toLowerCase().endsWith('.pdf') ? originalName.slice(0, -4) : originalName;
  const kindSuffix = type === 'mono' ? 'translated' : 'bilingual';
  const newFilename = sanitizePdfFilename(`${baseName}_${kindSuffix}.pdf`, `${kindSuffix}.pdf`);

  const initHeaders: any = {}
  const rangeHeader = c.req.header('Range')
  if (rangeHeader) {
    initHeaders['Range'] = rangeHeader
  }

  const resp = await fetchPrivateApi(c.env, `/internal/jobs/${id}/download?filename=${encodeURIComponent(newFilename)}&type=${encodeURIComponent(type)}`, {
    headers: initHeaders
  })

  if (resp.status === 409 || resp.status === 404) {
      return c.json({ error: 'File not found' }, 404)
  }
  if (!resp.ok) {
      return c.json({ error: 'Internal server error' }, 500)
  }

  const disposition = download ? "attachment" : "inline";
  const newHeaders = new Headers(resp.headers)
  newHeaders.set('Content-Disposition', contentDisposition(disposition, newFilename))
  newHeaders.set('Content-Type', 'application/pdf')
  newHeaders.set('Cache-Control', 'private, no-store')
  newHeaders.set('X-Content-Type-Options', 'nosniff')
  newHeaders.set('Referrer-Policy', 'no-referrer')

  return new Response(resp.body, {
    status: resp.status,
    headers: newHeaders
  })
})


// --- Agent APIs (Internal polling from PC) ---

app.use('/agent/*', async (c, next) => {
  const token = c.req.header('Authorization')
  const agentToken = c.env.AGENT_TOKEN
  if (!agentToken || !token || !timingSafeEqual(token, `Bearer ${agentToken}`)) {
    return c.json({ error: 'Unauthorized agent' }, 401)
  }
  await next()
})

// The existing PC poll reconciles durable tombstones independently of
// the original DELETE HTTP request or guest receipt lifetime.
app.post('/agent/reconcile-deletions', async (c) => {
  let body: Record<string, unknown>;
  try { body = await c.req.json(); } catch { return c.json({error: 'invalid_body'}, 400); }
  if (!body || typeof body.worker_id !== 'string' || !body.worker_id.trim() || body.worker_id.length > 128) {
    return c.json({error: 'invalid_worker_id'}, 400);
  }
  const workerId = body.worker_id.trim();
  const cursor = typeof body.cursor === 'string' && body.cursor.length <= 128 ? body.cursor : '';
  // A Worker invocation may die after creating an uploading row. The same
  // two-hour recovery bound as the translation lease prevents permanent
  // orphaned inputs, without ever queueing an unconfirmed upload.
  await c.env.DB.prepare(`UPDATE jobs SET status='deleting', progress_phase='deleting',
    error_message='Upload abandoned before completion'
    WHERE status='uploading' AND deleted_at IS NULL
      AND (julianday(created_at) <= julianday('now', '-2 hours')
        OR (owner_type='public' AND julianday(public_expires_at) <= julianday('now')))`).run();
  const { results } = await c.env.DB.prepare(
    `SELECT id FROM jobs WHERE status='deleting' AND deleted_at IS NULL
      AND (worker_id IS NULL OR worker_id=?) AND id > ?
      ORDER BY id LIMIT 8`
  ).bind(workerId, cursor).all<{id: string}>();
  let finalized = 0;
  for (const job of results) {
    try {
      const cleanup = await fetchPrivateApi(c.env, `/internal/files/${encodeURIComponent(job.id)}/delete`, {method: 'POST'});
      // Only an explicit completed cleanup, never 202 or a failed request.
      if (cleanup.status !== 200) continue;
      const result = await c.env.DB.prepare(
        `UPDATE jobs SET status='deleted', progress_phase='deleted', deleted_at=datetime('now')
          WHERE id=? AND status='deleting' AND deleted_at IS NULL
          AND (worker_id IS NULL OR worker_id=?)`
      ).bind(job.id, workerId).run();
      finalized += result.meta.changes;
    } catch (err) {
      console.error('Deletion reconciliation failed for job', job.id, err);
    }
  }
  return c.json({finalized, next_cursor: results.length === 8 ? results[results.length-1].id : ''});
});

app.post('/agent/claim', async (c) => {
  const body = await c.req.json()
  const workerId = typeof body.worker_id === 'string' && body.worker_id.trim()
    ? body.worker_id.trim().slice(0, 128)
    : 'default-worker'

  // Treat claimed_at as a lease heartbeat. Recover work after an agent crash/hang,
  // while never resurrecting already-expired public jobs.
  await c.env.DB.batch([
    c.env.DB.prepare(`
      UPDATE jobs
      SET status = 'queued', worker_id = NULL, claimed_at = NULL, started_at = NULL,
          progress_phase = 'requeued', progress_message = 'Recovered after agent lease timeout'
      WHERE status = 'running'
        AND deleted_at IS NULL
        AND claimed_at IS NOT NULL
        AND julianday(claimed_at) <= julianday('now', '-2 hours')
        AND (owner_type <> 'public' OR (public_expires_at IS NOT NULL AND julianday(public_expires_at) > julianday('now')))
    `),
    c.env.DB.prepare(`
      UPDATE jobs
      SET status = 'failed', finished_at = CURRENT_TIMESTAMP,
          progress_phase = 'failed', error_message = 'Public job expired before processing completed'
      WHERE owner_type = 'public'
        AND status IN ('queued', 'running')
        AND deleted_at IS NULL
        AND public_expires_at IS NOT NULL
        AND julianday(public_expires_at) <= julianday('now')
    `)
  ])

  // Delayed jobs stay in the same durable queue, but cannot be claimed before quota reset.
  const job = await c.env.DB.prepare(`SELECT id, original_filename, llm_source, llm_base_url, llm_model, encrypted_api_key_snapshot, api_key_snapshot_iv, owner_type, created_at, public_client_hash, public_ip_hash, public_expires_at, file_size_bytes, turnstile_verified, llm_credential_mode, target_language FROM jobs WHERE status = 'queued' AND deleted_at IS NULL AND (deferred_until IS NULL OR julianday(deferred_until) <= julianday('now')) AND (owner_type <> 'public' OR (public_expires_at IS NOT NULL AND julianday(public_expires_at) > julianday('now'))) ORDER BY created_at ASC LIMIT 1`).first()
  if (!job) return c.json({ job: null })

  let decryptedApiKey = null;
  if (job.encrypted_api_key_snapshot && job.api_key_snapshot_iv && c.env.USER_SETTINGS_SECRET) {
    try {
      decryptedApiKey = await decryptApiKey(
        job.encrypted_api_key_snapshot as string,
        job.api_key_snapshot_iv as string,
        c.env.USER_SETTINGS_SECRET,
        `job_llm_snapshot:${job.id}`
      );
    } catch (e) {
      console.error("Failed to decrypt snapshot api key for job", job.id);
      await c.env.DB.prepare(`UPDATE jobs SET status = 'failed', error_message = 'Failed to decrypt LLM settings snapshot' WHERE id = ?`).bind(job.id).run();
      return c.json({ job: null });
    }
  }

  const snapshotsRes = await c.env.DB.prepare(`SELECT * FROM job_api_provider_snapshots WHERE job_id = ? ORDER BY priority ASC`).bind(job.id).all();
  let provider_snapshots = [];
  if (snapshotsRes.results) {
    for (const snap of snapshotsRes.results) {
      let snapDecryptedKey = null;
      if (snap.encrypted_api_key && snap.api_key_iv && c.env.USER_SETTINGS_SECRET) {
        try {
          snapDecryptedKey = await decryptApiKey(
            snap.encrypted_api_key as string,
            snap.api_key_iv as string,
            c.env.USER_SETTINGS_SECRET,
            `job_api_provider:${job.id}`
          );
        } catch (e) {
          console.error("Failed to decrypt snapshot api key for provider snapshot", snap.id);
        }
      }
      provider_snapshots.push({
        id: snap.id,
        display_name: snap.display_name,
        provider_type: snap.provider_type,
        base_url: snap.base_url,
        model: snap.model,
        api_key: snapDecryptedKey,
        priority: snap.priority,
        timeout_seconds: snap.timeout_seconds,
        reasoning_effort: snap.reasoning_effort
      });
    }
  }

  const now = new Date().toISOString()
  const result = await c.env.DB.prepare(
    `UPDATE jobs SET status = 'running', worker_id = ?, claimed_at = ?, started_at = ?,
       progress_phase = CASE WHEN deferred_until IS NOT NULL THEN 'resuming' ELSE progress_phase END,
       progress_message = CASE
         WHEN deferred_until IS NOT NULL AND progress_phase = 'waiting_provider'
           THEN 'Retrying after Gemini provider interruption'
         WHEN deferred_until IS NOT NULL AND progress_phase = 'waiting_quota'
           THEN 'Resuming after free API quota reset'
         WHEN deferred_until IS NOT NULL THEN 'Resuming translation'
         ELSE progress_message END,
       deferred_until = NULL
     WHERE id = ? AND status = 'queued'
       AND deleted_at IS NULL
       AND (deferred_until IS NULL OR julianday(deferred_until) <= julianday('now'))`
  ).bind(workerId, now, now, job.id).run()

  if (result.meta.changes === 1) {
    return c.json({
      job: {
        id: job.id,
        claimed_at: now,
        // Trusted D1 lifetime metadata: only the private PC agent receives this.
        // It must not invent a longer retention window for cached source paragraphs.
        owner_type: job.owner_type,
        created_at: job.created_at,
        public_expires_at: job.public_expires_at,
        llm_settings: {
          source: job.llm_source,
          base_url: job.llm_base_url,
          model: job.llm_model,
          api_key: decryptedApiKey
        },
        lang_out: job.target_language || 'ja',
        provider_snapshots
      }
    })
  }
  return c.json({ job: null })
})

// Requeue on a verified Free quota exhaustion, not on arbitrary provider errors.
app.post('/agent/jobs/:id/defer', async (c) => {
  const id = c.req.param('id');
  let body: Record<string, unknown>;
  try { body = await c.req.json(); } catch { return c.json({error:'invalid_request'},400); }
  const retrySeconds = body?.retry_after_seconds;
  const leaseWorkerId = body?.worker_id;
  const leaseClaimedAt = body?.claimed_at;
  const deferReason=body?.reason;
  if((deferReason !== 'quota_exhausted' && deferReason !== 'provider_unavailable') ||
     typeof retrySeconds !== 'number' || !Number.isInteger(retrySeconds) ||
     retrySeconds < 1 || retrySeconds > 604800 ||
     typeof leaseWorkerId !== 'string' || leaseWorkerId.length < 1 || leaseWorkerId.length > 128 ||
     typeof leaseClaimedAt !== 'string' || leaseClaimedAt.length < 10 || leaseClaimedAt.length > 48 ||
     !Number.isFinite(Date.parse(leaseClaimedAt))) {
    return c.json({error:'invalid_quota_deferral'},400);
  }

  const due = new Date(Date.now() + retrySeconds * 1000).toISOString();
  const deferPhase=deferReason === 'provider_unavailable' ? 'waiting_provider' : 'waiting_quota';
  const deferMessage=deferReason === 'provider_unavailable'
    ? 'Gemini provider temporarily unavailable; scheduled to retry'
    : 'Waiting for free API quota reset';
  const result = await c.env.DB.prepare(`
    UPDATE jobs
       SET status='queued', deferred_until=?, defer_count=defer_count+1,
           worker_id=NULL, claimed_at=NULL, started_at=NULL, finished_at=NULL,
           progress_phase=?,
           progress_message=?, error_message=NULL
     WHERE id=? AND status='running' AND deleted_at IS NULL
       -- The client sends the original claim timestamp; claimed_at is
       -- refreshed on each progress heartbeat while started_at is stable.
       AND worker_id=? AND started_at=?
       AND defer_count < 24
       -- Guest receipts expire after 24h: never promise to resume a job
       -- at a deadline when it will no longer be retrievable.
       AND (owner_type <> 'public' OR
           (public_expires_at IS NOT NULL AND julianday(public_expires_at) > julianday(?)))
  `).bind(due,deferPhase,deferMessage,id,leaseWorkerId,leaseClaimedAt,due).run();
  if(result.meta.changes !== 1) return c.json({error:'job_not_deferrable'},409);
  return c.json({ok:true,status:'queued',progress_phase:deferPhase,deferred_until:due});
});

app.post('/agent/jobs/:id/provider_stats', async (c) => {
  const id = c.req.param('id')

  // Check if job exists
  const jobExists = await c.env.DB.prepare(`SELECT id FROM jobs WHERE id = ? AND deleted_at IS NULL`).bind(id).first();
  if (!jobExists) {
    return c.json({ error: 'job_not_found' }, 404);
  }

  const body = await c.req.json()
  const stats = body.stats;

  if (!Array.isArray(stats)) {
    return c.json({ error: 'invalid_format' }, 400);
  }

  const sanitizeError = (err: string | null) => {
    if (!err) return null;
    let safeErr = String(err);
    // Remove auth headers or tokens
    safeErr = safeErr.replace(/Bearer\s+[A-Za-z0-9\-\._~+\/]+=*/gi, "Bearer ***");
    safeErr = safeErr.replace(/api_key=[A-Za-z0-9\-\._~+\/]+=*/gi, "api_key=***");
    safeErr = safeErr.replace(/(sk-[A-Za-z0-9]{20,})/gi, "sk-***");
    // Truncate to 500 chars
    if (safeErr.length > 500) {
      safeErr = safeErr.substring(0, 497) + "...";
    }
    return safeErr;
  };

  const stmts = stats.map((stat: any) =>
    c.env.DB.prepare(`
      UPDATE job_api_provider_snapshots
      SET
        total_requests = ?,
        success_count = ?,
        failure_count = ?,
        last_http_status = ?,
        last_error = ?,
        rate_limit_count = ?
      WHERE id = ? AND job_id = ?
    `).bind(
      stat.total_requests || 0,
      stat.success_count || 0,
      stat.failure_count || 0,
      stat.last_http_status || null,
      sanitizeError(stat.last_error),
      stat.rate_limit_count || 0,
      stat.provider_snapshot_id,
      id
    )
  );

  if (stmts.length > 0) {
    await c.env.DB.batch(stmts);
  }

  return c.json({ ok: true })
})

app.post('/agent/jobs/:id/attempts', async (c) => {
  const id = c.req.param('id')
  const body = await c.req.json()
  const { provider_snapshot_id, provider_order, display_name, model, status, http_status, error_message, started_at, finished_at } = body;

  const snap_id = provider_snapshot_id || '';
  const existing = await c.env.DB.prepare(`SELECT id FROM job_api_provider_attempts WHERE job_id = ? AND snapshot_id = ?`).bind(id, snap_id).first();

  let final_finished_at = finished_at || null;
  if (!final_finished_at && (status === 'completed' || status === 'failed')) {
    final_finished_at = new Date().toISOString();
  }

  if (existing) {
    await c.env.DB.prepare(`
      UPDATE job_api_provider_attempts
      SET status = ?, http_status = ?, error_message = ?, finished_at = coalesce(?, finished_at)
      WHERE id = ?
    `).bind(status || 'running', http_status || null, error_message || null, final_finished_at, existing.id).run();
  } else {
    await c.env.DB.prepare(`
      INSERT INTO job_api_provider_attempts (id, job_id, snapshot_id, provider_order, display_name, model, status, http_status, error_message, started_at, finished_at)
      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, coalesce(?, CURRENT_TIMESTAMP), ?)
    `).bind(crypto.randomUUID(), id, snap_id, provider_order || 1, display_name || '', model || '', status || 'running', http_status || null, error_message || null, started_at || null, final_finished_at).run();
  }

  return c.json({ ok: true })
})

app.post('/agent/jobs/:id/progress', async (c) => {
  const id = c.req.param('id')
  const body = await c.req.json()
  const now = new Date().toISOString()

  let status = body.status || 'running';
  // Only the succeeded endpoint may finalize a verified PDF.
  if (status === 'succeeded' || status === 'completed') {
    return c.json({error: 'use_succeeded_endpoint'}, 400);
  }

  const phase = body.progress_phase || '';
  const message = body.progress_message || '';
  const errorMsg = body.error_message || null;
  const logTail = body.log_tail || null;
    let executionMetadata = null;
  if (body.execution_metadata) {
    try {
      const meta = typeof body.execution_metadata === 'string' ? JSON.parse(body.execution_metadata) : body.execution_metadata;

      const parsed = {
        provider: String(meta.provider || '').substring(0, 50),
        engine: String(meta.engine || '').substring(0, 50),
        route: String(meta.route || '').substring(0, 50),
        router_used: Boolean(meta.router_used),
        backend_git_sha: String(meta.backend_git_sha || '').substring(0, 50),
        ...(attemptEpoch(meta) ? {attempt_epoch:attemptEpoch(meta)} : {}),
        ...(attemptNumber(meta) ? {attempt_number:attemptNumber(meta)} : {})
      };

      executionMetadata = JSON.stringify(parsed);
      if (executionMetadata.length > 1024) executionMetadata = null;
    } catch(e) {
      executionMetadata = null;
    }
  }
  const activeProviderName = body.active_provider_name || null;

  const existing=await c.env.DB.prepare(
    `SELECT progress_percent,execution_metadata FROM jobs WHERE id = ?`
  ).bind(id).first();
  if (!existing) return c.json({error:'Not found'},404);
  const oldPercent=Number(existing.progress_percent ?? 0);
  const oldEpoch=parseAttemptEpoch(existing.execution_metadata);
  const newEpoch=parseAttemptEpoch(executionMetadata);
  const {percent:newPercent,stale}=nextJobProgress(
    oldPercent,oldEpoch,body.progress_percent,newEpoch,status
  );
  if (stale) return c.json({ok:true,ignored_stale_attempt:true});

  if (status === 'failed') {
    await c.env.DB.prepare(
      `UPDATE jobs SET status = 'failed', finished_at = ?, progress_percent = ?, progress_phase = ?, error_message = ?, log_tail = ?, execution_metadata = coalesce(?, execution_metadata), active_provider_name = coalesce(?, active_provider_name) WHERE id = ? AND status = 'running'`
    ).bind(now, newPercent, phase, errorMsg, logTail, executionMetadata, activeProviderName, id).run()
  } else if (status === 'completed') {
    const expiresAt = new Date(Date.now() + 7 * 24 * 60 * 60 * 1000)
    await c.env.DB.prepare(
      `UPDATE jobs SET status = 'completed', finished_at = ?, download_expires_at = CASE WHEN retention_exempt = 1 THEN NULL ELSE ? END, progress_percent = ?, progress_phase = ?, progress_message = ?, log_tail = ?, execution_metadata = coalesce(?, execution_metadata), active_provider_name = coalesce(?, active_provider_name) WHERE id = ? AND status = 'running'`
    ).bind(now, expiresAt.toISOString(), newPercent, phase, message, logTail, executionMetadata, activeProviderName, id).run()
  } else {
    await c.env.DB.prepare(
      `UPDATE jobs SET status = 'running', claimed_at = ?, progress_percent = ?, progress_phase = ?, progress_message = ?, log_tail = ?, execution_metadata = coalesce(?, execution_metadata), active_provider_name = coalesce(?, active_provider_name) WHERE id = ? AND status = 'running'`
    ).bind(now, newPercent, phase, message, logTail, executionMetadata, activeProviderName, id).run()
  }
  return c.json({ ok: true })
})

app.post('/agent/jobs/:id/succeeded', async (c) => {
  const id = c.req.param('id')
  const now = new Date()
  const expiresAt = new Date(now.getTime() + 7 * 24 * 60 * 60 * 1000)

  let body: Record<string, any> = {};
  try { body = await c.req.json(); } catch(e) {}

  let executionMetadata = null;
  if (body.execution_metadata) {
    try {
      const meta = typeof body.execution_metadata === 'string' ? JSON.parse(body.execution_metadata) : body.execution_metadata;
      executionMetadata = JSON.stringify({
        provider: String(meta.provider || '').substring(0, 50),
        engine: String(meta.engine || '').substring(0, 50),
        route: String(meta.route || '').substring(0, 50),
        router_used: Boolean(meta.router_used),
        backend_git_sha: String(meta.backend_git_sha || '').substring(0, 50),
        ...(attemptEpoch(meta) ? {attempt_epoch:attemptEpoch(meta)} : {}),
        ...(attemptNumber(meta) ? {attempt_number:attemptNumber(meta)} : {})
      });
      if (executionMetadata.length > 1024) executionMetadata = null;
    } catch(e) { executionMetadata = null; }
  }

  if (executionMetadata) {
    await c.env.DB.prepare(
      `UPDATE jobs SET status = 'completed', finished_at = ?, download_expires_at = CASE WHEN retention_exempt = 1 THEN NULL ELSE ? END, progress_percent = 100, progress_phase = 'completed', execution_metadata = COALESCE(?, execution_metadata) WHERE id = ? AND status = 'running'`
    ).bind(now.toISOString(), expiresAt.toISOString(), executionMetadata, id).run()
  } else {
    await c.env.DB.prepare(
      `UPDATE jobs SET status = 'completed', finished_at = ?, download_expires_at = CASE WHEN retention_exempt = 1 THEN NULL ELSE ? END, progress_percent = 100, progress_phase = 'completed' WHERE id = ? AND status = 'running'`
    ).bind(now.toISOString(), expiresAt.toISOString(), id).run()
  }
  return c.json({ ok: true })
})

app.post('/agent/jobs/:id/failed', async (c) => {
  const id = c.req.param('id')
  const now = new Date()

  let body: Record<string, any> = {};
  try { body = await c.req.json(); } catch(e) {}

  let executionMetadata = null;
  if (body.execution_metadata) {
    try {
      const meta = typeof body.execution_metadata === 'string' ? JSON.parse(body.execution_metadata) : body.execution_metadata;
      executionMetadata = JSON.stringify({
        provider: String(meta.provider || '').substring(0, 50),
        engine: String(meta.engine || '').substring(0, 50),
        route: String(meta.route || '').substring(0, 50),
        router_used: Boolean(meta.router_used),
        backend_git_sha: String(meta.backend_git_sha || '').substring(0, 50),
        ...(attemptEpoch(meta) ? {attempt_epoch:attemptEpoch(meta)} : {}),
        ...(attemptNumber(meta) ? {attempt_number:attemptNumber(meta)} : {})
      });
      if (executionMetadata.length > 1024) executionMetadata = null;
    } catch(e) { executionMetadata = null; }
  }

  const failedMessage=typeof body.error_message==='string' && body.error_message.trim()
    ? body.error_message.trim().slice(0,500) : 'Failed to process';
  if (executionMetadata) {
    await c.env.DB.prepare(
      `UPDATE jobs SET status = 'failed', finished_at = ?, error_message = ?, progress_phase = 'failed', execution_metadata = COALESCE(?, execution_metadata) WHERE id = ? AND status = 'running'`
    ).bind(now.toISOString(), failedMessage, executionMetadata, id).run()
  } else {
    await c.env.DB.prepare(
      `UPDATE jobs SET status = 'failed', finished_at = ?, error_message = ?, progress_phase = 'failed' WHERE id = ? AND status = 'running'`
    ).bind(now.toISOString(), failedMessage, id).run()
  }
  return c.json({ ok: true })
})

app.post('/agent/heartbeat', async (c) => {
  return c.json({ ok: true })
})

app.get('/admin/pc-api-health', async (c) => {
  const token = c.req.header('Authorization');
  const agentToken = c.env.AGENT_TOKEN;
  if (!agentToken || !token || !timingSafeEqual(token, `Bearer ${agentToken}`)) {
    return c.json({ error: 'Unauthorized admin' }, 401);
  }
  try {
    const resp = await fetchPrivateApi(c.env, '/internal/healthz');
    return c.json({ ok: true, pc_api_status: resp.status });
  } catch (err: any) {
    return c.json({ ok: false, error: err.message }, 502);
  }
})

// --- Production Smoke Test Endpoint ---
app.post('/internal/smoke/job', async (c) => {
  const token = c.req.header('X-Smoke-Token');
  if (!c.env.SMOKE_TOKEN || !token || !timingSafeEqual(token, c.env.SMOKE_TOKEN)) {
    return c.json({ error: 'Not found' }, 404);
  }
  console.log("smoke_auth_ok");

  try {
    const id = crypto.randomUUID();
    const formData = await c.req.formData();
    const file = formData.get('pdf') as unknown as File;
    if (!file) return c.json({ error: 'No pdf file' }, 400);

    const receipt = crypto.randomUUID();
    const publicReceiptHash = await hmacSha256Hex(securitySecret(c.env, 'receipt'), receipt);

    const now = new Date();
    now.setHours(now.getHours() + 1); // 1 hour expiry for smoke job
    const publicExpiresAt = now.toISOString();

    const fileSizeBytes = file.size;
    console.log("smoke_pdf_prepared");

    // Exercise the same server-side free chain as ordinary API-key-free jobs.
    const smokeProviders = await buildPublicFallbackSnapshots(c.env, id);
    if (!smokeProviders || smokeProviders.length === 0) {
      return c.json({ error: 'public_fallback_not_configured' }, 503);
    }
    const primaryProvider = smokeProviders[0];
    const llm_source = primaryProvider.provider_type;
    const llm_base_url = primaryProvider.base_url;
    const llm_model = primaryProvider.model;
    const llm_credential_mode = 'free_fallback';

    console.log("smoke_d1_insert_start");
    // 1. Insert to D1
    await c.env.DB.prepare(
      `INSERT INTO jobs (
        id, user_id, original_filename, status,
        llm_source, llm_base_url, llm_model,
        encrypted_api_key_snapshot, api_key_snapshot_iv, api_key_key_version,
        owner_type, public_receipt_hash, public_client_hash, public_ip_hash,
        public_expires_at, file_size_bytes, turnstile_verified, llm_credential_mode
      ) VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
    ).bind(
      id, 'smoke_user', file.name,
      llm_source, llm_base_url, llm_model,
      primaryProvider.legacy_encrypted_api_key, primaryProvider.legacy_api_key_iv, primaryProvider.legacy_api_key_key_version,
      'public', publicReceiptHash, null, null,
      publicExpiresAt, fileSizeBytes, 1, llm_credential_mode
    ).run()

    // Insert the full keyed-primary -> native-free fallback chain.
    await c.env.DB.batch(smokeProviders.map(provider =>
      c.env.DB.prepare(`
        INSERT INTO job_api_provider_snapshots (id, job_id, display_name, provider_type, base_url, model, encrypted_api_key, api_key_iv, api_key_key_version, priority, timeout_seconds, reasoning_effort)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
      `).bind(
        crypto.randomUUID(), id, provider.display_name, provider.provider_type, provider.base_url, provider.model,
        provider.encrypted_api_key, provider.api_key_iv, provider.api_key_key_version, provider.priority,
        provider.timeout_seconds, provider.reasoning_effort
      )
    ));
    console.log("smoke_d1_insert_ok");

    console.log("smoke_job_created: id=", id)

    // 2. Stream to PC Private API
    const resp = await fetchPrivateApi(c.env, `/internal/files/${id}/input`, {
      method: 'PUT',
      body: file.stream(),
      // @ts-ignore
      duplex: 'half'
    })

    if (!resp.ok) {
      const privateBody = await resp.text().catch(() => "");
      await c.env.DB.prepare(`UPDATE jobs SET status = 'failed', error_message = 'Upload failed' WHERE id = ?`).bind(id).run()
      return c.json({ error: 'private_api_upload_failed', status: resp.status, body: privateBody }, 502)
    }

    c.executionCtx.waitUntil(
      fetchPrivateApi(c.env, '/internal/wake', { method: 'POST' })
        .catch(err => console.error("Failed to wake PC API", err))
    )

    return c.json({ id, receipt });
  } catch (err: any) {
    if (err.message && err.message.includes('D1_ERROR') && err.message.includes('timeout')) {
      return c.json({ error: 'd1_timeout', message: err.message }, 500);
    }
    return c.json({
      error: "internal_error",
      message: err instanceof Error ? err.message : String(err),
    }, 500);
  }
});

export default app
