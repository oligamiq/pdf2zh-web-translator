# PDFTR stage-only encrypted, job-bound translation cache archive

Created 2026-11-24. Existing plan is to safely resume jobs when Gemini Free quota resets; not a new user policy or a production deployment approval.

## Requirement and trust boundary

The current in-process pdf2zh-next cache at `$HOME/.cache/pdf2zh_next/cache.v1.db` is plaintext, not mounted to persistent /data. Keeping the entire plaintext SQLite cache in /data would outlive the guest's 24-hour receipt and permit cross-job information retention. A permitted staged improvement is to export **only a single job's rows** after a quota-deferred attempt, encrypted using AES-256-GCM, and reimport only that job's rows when the same ID is claimed again. The PC agent integration/retention lifecycle is implemented and tested in a mock agent flow; **no production activation, secret installation or end-to-end crash/privacy certification is authorized by this design**.

## Decisions (assistant design)

1. Encryption at rest using an independent 32-byte binary key supplied through a future `PDFTR_TRANSLATION_CACHE_KEY_HEX` Secret (64 hex characters). No key auto-generation, fallback to user PDF data-derived key, or reuse of Google API key. Without a valid key, archive writing and restoring are disabled/fail closed.
2. File archive names are SHA256(job_id) digests, not raw user filenames/IDs. AAD binds job ID and expiry to ciphertext. Only entries with the exact job-specific `route-<14hex>` model cache setting may be exported. Restore verifies all rows before modifying SQLite. Only synthetic test values may be logged.
3. Archive root under `/data/cache/pdftr-job-archives` has owner-only access; files mode 0600 and write via atomic rename. Archive expiry must be supplied explicitly by the trusted D1 claim metadata, bounded to 24h for public jobs and max 7d for registered jobs; never infer infinite lifetime. The archive expiry header is for cleanup without decrypting content. Do not extend retention policy.
4. Deletion must cover encrypted archive AND in-process cache entries belonging to the job. Expired archive sweep should run via existing PC agent polling and at startup, not a new scheduled task. Protect against symlinks/path traversal and large archives.
5. For crash-window privacy, process-local plaintext SQLite must be scrubbed after durable export and on terminal/deleted jobs; archive remains opaque unless key is available. A complete privacy guarantee still requires verifying deletion on container teardown and error paths. If any gap remains, keep production feature disabled.
6. Preliminary unit tests may use a sample SQLite schema with anonymized synthetic rows. Actual pdf2zh-next synthetic two-page staging integration with two distinct HOME directories and local fake API was executed; see docs/experiments/pdftr-encrypted-job-cache-roundtrip-20261124.md. A synthetic roundtrip is not proof of crash-safe production persistence, real Gemini translation quality, or data-protection compliance.

## Required tests

- Per-job archive save, encrypt (not plaintext), restore without cross-job contamination, and mode 0600; two independent jobs in one SQLite DB.
- Wrong job/key or ciphertext tampering cannot decrypt or insert any content; no plaintext printed in errors.
- Expiry rejection and sweeper; reject malformed keys, symlinks and paths.
- Max payload guards and clear-metadata format validation.
- On validation failure, preserve existing cache DB and report failure (no partial restore).
- Integration with D1 claim / PC agent / delete route and real BabelDOC restart remains to be completed before enabling.
