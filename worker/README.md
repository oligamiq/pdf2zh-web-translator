# pdf2zh-worker

This is the Cloudflare Worker API Gateway for the pdf2zh Web V2 system.

## Local Development

You can run the worker locally using `npm run dev`.
Before running, you should create a local D1 database:

```bash
wrangler d1 migrations apply pdf2zh-web --local
# Or if using schema.sql directly:
wrangler d1 execute pdf2zh-db --local --file=./schema.sql
```

Set your local secrets in `.dev.vars`:
```env
PROXY_SECRET=mock_proxy_secret
AGENT_TOKEN=mock_agent_token
```

## Deployment

1. Create a D1 database:
   ```bash
   wrangler d1 create pdf2zh-db
   ```
2. Update `wrangler.toml` with the generated `database_id`.
3. Apply schema to remote:
   ```bash
   wrangler d1 execute pdf2zh-db --remote --file=./schema.sql
   ```
4. Put secrets:
   ```bash
   wrangler secret put PROXY_SECRET
   wrangler secret put AGENT_TOKEN
   ```
5. Deploy:
   ```bash
   npm run deploy
   ```

## PDFTR-owned shared weekly Free Gemini request pool (staged, not deployed)

The Free Gemini relay `POST /internal/gemini/v1/chat/completions` consumes one
**shared** weekly budget credit for every authenticated valid request admitted
to the Gemini Gateway, regardless of user, provider result or SSE success.
Other clients of the central Gemini Gateway do not consume this PDFTR counter.
A provider 429 still consumes the attempted request. A request rejected before
forwarding by PDFTR is not charged. Normal BYOK providers do not use this relay.

**Production prerequisites, in order:**
1. Apply the existing migrations, including
   `worker/migrations/0017_free_weekly_gateway_requests.sql`, to the **existing**
   PDFTR D1 (do not overwrite production with schema.sql).
2. Set `PDFTR_FREE_WEEKLY_REQUEST_LIMIT` to the operator-approved positive
   integer weekly request-attempt cap via Cloudflare Workers configuration.
   No default capacity is assumed; missing/invalid setting or missing D1 schema
   causes 503 fail-closed, never an unmetered Gemini request.
3. Preserve separately configured `PDFTR_GEMINI_PROXY_TOKEN` and
   `GEMINI_GATEWAY_BEARER` Secrets, private Service Binding and current
   per-user daily job limits.
4. Verify staged synthetic full PDF translation, real Google Free limits,
   storage/privacy terms, and frontend release gates before deploying.

Each Monday at **00:00 Asia/Tokyo** starts a new weekly counter automatically,
without a scheduled reset. `GET /limits` exposes read-only
`free_shared_weekly_requests` with `limit`, `used`, `remaining`,
`week_start`, `reset_at`, `unit: gateway_requests` and `shared: true`
when configured. Rejected requests return HTTP 429 and `Retry-After` until
the next week. User-specific daily job caps and file limits are unchanged.

This counter is an **application-side budget, not a reservation of Google's
real quotas**. Google may reject requests earlier due to project/model
RPM/TPM/RPD and the existing Gateway cooldown. When this pool is exhausted,
the existing native SiliconFlow Free fallback may still be used by the PC
translation engine. Do not enable Paid plans or deploy without an actual
capacity choice and release verification.
