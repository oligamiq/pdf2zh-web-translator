# PDFTR bounded 503 origin diagnostic release (2026-12-10)

This diagnostic is PC-only. It uses the existing *production* PC API image
`pdftr-pc-api:missing-ledger-failclosed-20261210-candidate` as its immutable
base and copies **only** the reviewed `router.py`, keeping prior Japanese
translation-quality, security, cache, progress, and 503 defer changes.

The new code logs only one fixed allowlisted code from the **already buffered**
HTTP 503 response on PDFTR's exact Gateway URL. It never writes upstream error
messages or prompts, keys or project identifiers. It distinguishes
`upstream_error` (Google returned 503) from locally produced
`capacity_busy`, `coordinator_unavailable`, `model_catalog_unavailable`, etc.
No shared Gateway version, DSH 0% canary, Cloudflare secrets or provider model is
changed. The diagnostic does **not** expose Google's finer-grained
`error.status`; those details are still unknown.

## Build and validate without network

```sh
cmp pc-api-python/router.py release-gateway503-origin/router.py
docker build --network=none -t pdftr-pc-api:gateway503-origin-20261210-candidate release-gateway503-origin
# Run a bounded, offline fixed-code import test inside the new image.
docker run --rm --network=none --entrypoint python3 \
 pdftr-pc-api:gateway503-origin-20261210-candidate -c \
 'import sys,json;sys.path.insert(0,"/app");from router import safe_gateway_503_code;raw=json.dumps({"error":{"code":"upstream_error"}}).encode();assert safe_gateway_503_code(raw) == "upstream_error"'
```

## Exact production Compose layers

All overlays must be verified against the running PC API **before** any
replacement. The current six preceding layers are:

```sh
cd /home/oligami/projects/pdf2zh-web-translator
args=(docker compose -p v2 \
  -f docker-compose.yml \
  -f docker-compose.autodeploy.yml \
  -f /mnt/hdd/projects/pdftr-ligature-fix-20261203/compose.ligature.yml \
  -f /mnt/hdd/projects/pdftr-99pct-recovery-20261209/release-prod-api/compose.job-recovery.yml \
  -f /mnt/hdd/projects/pdftr-gemini503-defer-20261210/release-provider503/compose.provider503.yml \
  -f /mnt/hdd/projects/pdftr-pc-recovery-main-20261210/release-failclosed-ledger/compose.failclosed-ledger.yml \
  -f /mnt/hdd/projects/pdftr-gateway503-origin-classification-20261210/release-gateway503-origin/compose.gateway503-origin.yml)
"${args[@]}" config --format json  # verify service image, env keys, volumes and network, do not print secrets
```

Confirm no active or queued nondeleted D1 jobs before switching. Preserve the
currently running image for rollback. When updating the PC API **always**
recreate the namespace-sharing `pc-api-port-forward` sidecar *immediately* after
recreating `pc-api`:

```sh
"${args[@]}" up -d --no-build --no-deps --force-recreate pc-api
"${args[@]}" up -d --no-build --no-deps --force-recreate pc-api-port-forward
```

Verify Docker PC `healthy`, the sidecar references the new PC container ID,
and `/health/pc-api` public **response body** has both `ok:true` and
`status:"ok"`; HTTP status 200 alone is not proof. Preserve a safe rollback
path to the six-layer prior Compose stack and **recreate both** services during
rollback. Do not change Worker/Gateway deployments, user historical jobs, or
invoke repeated Gemini smoke tests without new diagnostic evidence.

Local synthetic tests prove fixed classification; real successful translated
and bilingual PDFs remain a separate acceptance gate. If the last Gemini 503
continues, one synthetic smoke may be dispatched *after* deployment with D1
cleanup and metered-budget checks to classify the observed error.

## Verified deployment and cold-start timing correction (2026-12-10)

The production deployment run succeeded after a false rollback exposed a too-short
health gate. Actual Docker PC health check: `start_period=30s`, `interval=15s`,
`retries=4`, `timeout=5s`. A previous 15 x 2-second polling loop rolled back
an otherwise correct candidate while Docker still reported `starting`.
That rollback succeeded and recovered public `ok:true`; an extended 45 x
4-second readiness window was then run against the same image and succeeded.
The real smoke run 48570520769 recorded the fixed diagnostic
`pdftr_gateway_503_origin=upstream_error`: the protected Gateway received
HTTP 503 from Google's Gemini API, not from Gateway's local admission logic.
The synthetic job was durably deleted; this is **not** a passing Japanese
translated+bilingual PDF E2E, and no extra provider probes should be repeated
until there is a relevant provider-status change.

The current safe on-host deploy command is:

```sh
bash release-gateway503-origin/redeploy.sh
```

It is read-only/idempotent when the current candidate is already running and
both PC and sidecar/public-health checks pass. The script preflights zero
active user jobs before a genuine replacement and uses a maximum 180-second
health budget with coupled rollback. Both the historical fail-closed release
script and the current release script enforce this timing in regression tests.
