# PDFTR 2026-12-10: fail-closed legacy request-ledger and safe PC redeploy

## Problem and observed evidence

The live Gemini HTTP 503 recovery image `pdftr-pc-api:gemini503-defer-20261210-candidate` preserves cached router results and typed provider-unavailable deferral, but its `gemini_failed_segment_count` returns zero when a legacy/synthetic job has provider failures without a populated per-logical-request outcome ledger. This can incorrectly publish an incomplete translated PDF. The fix conservatively counts genuine positive integer failure counts for the exact Gemini Gateway provider **only when the request-outcome ledger is absent/empty**. When an outcome ledger is present, it remains authoritative: a successful retry resolves a failed logical request.

The new image `pdftr-pc-api:missing-ledger-failclosed-20261210-candidate` is based on the above live image, with **only** `/app/quota_defer.py` replaced by the reviewed, tested file. This is a release overlay, not a new rebuild from unreviewed, concurrently modified source. Image IDs verified after build:

- Previous rollback: `sha256:921dc5fab82afe83e11691058773ebe40f3195136db9d887f4090b6449ffa195`
- Current fail-closed: `sha256:6f48712d92eefe1781c047fa14e9cd6704ce18a2b741166990831a29d4deebda`

Source and tests are in main after GitHub PR #34 (`7394e3fee716ba362d6b0d031a683dd168f4e413`); the resulting tested module is copied into this release directory for provenance.

## Required coupled service restart

The Compose sidecar `pc-api-port-forward` uses `network_mode: service:pc-api`, which Docker converts into the **specific** PC container's network namespace ID. Recreating `pc-api` **alone** leaves the previously running sidecar bound to an obsolete namespace, even though the new PC container reports Docker `healthy`. This failure was **observed** at 22:47 JST: Worker `/health/pc-api` returned HTTP 200 but JSON `{"ok":false,"status":"offline","message":"PC conversion server is not reachable"}`.

The sidecar was recreated at 22:48 JST using exactly the same six Compose layers. Its network mode now references the new PC container ID; the internal `127.0.0.1:8081/internal/healthz` probe succeeded, and the real public Worker `/health/pc-api` returned `{"ok":true,"status":"ok"}`. No user jobs were queued/running at rollout; the weekly Gemini budget remained at 208.

**Never use HTTP status 200 alone** as a Worker-to-PC health assertion. Always validate both JSON fields `ok === true` and `status === "ok"`. Recreate the sidecar every time a PC container is recreated, and recreate it again on rollback.

## Reproducible operation on this host

Build the candidate only if both source image and this release overlay are available:

```sh
docker build --network=none -t pdftr-pc-api:missing-ledger-failclosed-20261210-candidate release-failclosed-ledger
```

`release-failclosed-ledger/redeploy.sh` performs a fresh read-only D1 zero-active-job gate, verifies the pinned old/new images, uses the historical Compose layers, recreates PC and then the sidecar, verifies actual public semantic health, and contains a rollback handler for failing rollouts. It refuses unknown current images or unavailable prerequisites. When the new image is already deployed it only revalidates health and does **not** recreate live containers.

```sh
bash release-failclosed-ledger/redeploy.sh
```

The script was tested safely against the already deployed candidate in idempotent mode: exit 0, `Already deployed and public VPC healthy`, no container replacements. Its destructive rollout/rollback branches have been manually exercised as two separate Compose operations but have **not** been run end-to-end through this new script. Preserve that distinction when reviewing it.

## Explicit boundaries

Do not rebuild the whole PC application from the old GitHub main (which previously lacked deployed recovery features), change Cloudflare Worker/Gateway model routing, touch the unrelated DSH Gateway 0%-traffic candidate, switch providers, retry historical user jobs, or claim the real translated/bilingual Japanese PDF acceptance is done. The latest real Gemini synthetic PDF test (Actions run `48557028326`) failed because Google upstream returned HTTP 503. The test job was deleted, and remaining budget was checked. This overlay does not cure Google upstream unavailability.
