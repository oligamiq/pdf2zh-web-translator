# PDFTR ChatGPT plan Companion — independent MIT SIWC integration

**Implementation status (2026-12-01):** The default local Companion uses the independent MIT Python package [`chatgpt-plan-auth`](https://github.com/guberm/chatgpt-plan-auth), pinned to `1.0.2`, **not** OpenAI's noncommercial-licensed DevKit. Its real OAuth/Responses flow is coded and verified with mocked HTTP, but **real ChatGPT sign-in, Free plan inference entitlement and actual quota usage have NOT been tested**. No production/Cloudflare changes.

## Architecture

`user's local PDFTR/BabelDOC` -> authenticated `127.0.0.1:18789/v1/chat/completions` (Node) -> isolated Python worker `-I`, one process per command -> user-owned Secret Service credentials -> **official** SIWC OAuth and `https://api.openai.com/v1/responses`.

- Only an independently published MIT client is used for PKCE, dynamic client registration (`dynamic_agent_client`), credential-refresh handling and real account model catalog. No browser cookies, ChatGPT `backend-api`, API key, partner secret or noncommercial DevKit code is used.
- The Python layer separately verifies the OAuth **ID token signature against OpenAI's JWKS**, its issuer, audience, nonce, expiration and subject **before** saving. On refresh it retains the previously verified ID token rather than storing an unverified replacement. The selected user's issued client ID and opaque stable host ID must remain unchanged.
- OAuth credentials (access/refresh/ID tokens) are stored exclusively in the local **Linux Secret Service OS keyring**, through `secret-tool`, with no plaintext file fallback. Host ID and interprocess refresh lock are under an owner-only local state directory (`~/.config/pdftr-chatgpt-plan`, or `XDG_CONFIG_HOME`). No tokens are returned to Node or written to CLI logs.
- The Python process uses an exclusive Linux host lock, preventing concurrent token-rotation races. It only sends `store:false` and `stream:true`, accepts text-only requests and refuses incomplete Responses streams; the model is selected from the **actual account catalog**. It never retries a failed inference (including 429, 5xx).
- Node retains its existing account-scoped in-memory cache, local API secret, sequential queue, cancellation, request/input caps, quota latch and native PDF staging/quality gate.

## Licensing and availability

`chatgpt-plan-auth==1.0.2` has an MIT license (upstream Git SHA `83505ca57fd490603cc52c216723a53d195f5a70`, PyPI published 2026-10-16). **The upstream library is not vendored.** Separate code licenses do not grant rights to commercial or hosted SIWC plan sharing under OpenAI's applicable service terms. A user can sign in without receiving `chatgpt.tokens.use.direct`; such accounts are shown as connected but cannot send inference. **ChatGPT Free inference access remains unverified.** Never promise or bill for a plan usage path on an ineligible account.

Do not expose this Companion as a shared/multitenant HTTP proxy, forward its bearer token or OAuth credentials to the PDFTR public site or store credentials in Cloudflare. Public PDFTR service translation stays on its existing provider paths until there is separate product authorization.

## Local-only setup (Linux)

Requirements: Node 22+, Python 3.10+, an unlocked Linux Secret Service keyring (`gnome-keyring` or equivalent), `secret-tool` from `libsecret-tools`, and a user-controlled graphical browser. On Debian/Ubuntu, `libsecret-tools` provides the command; the Xubuntu test host has **no system installation**, but a user-scoped copy extracted under the Git-ignored `companion/.runtime/tools/` was tested against the running GNOME Keyring. No account sign-in was attempted in automated tests.

```sh
# From the PDFTR original repository feature branch root:
uv venv companion/.venv --python python3
uv pip sync companion/python/requirements-lock.txt \
  --python companion/.venv/bin/python --require-hashes

node companion/src/cli.mjs check-keyring  # Confirms OS keyring access; no OAuth inference
node companion/src/cli.mjs login          # Explicit browser OAuth/PKCE registration
node companion/src/cli.mjs status         # Distinguishes connected vs sharing-permitted
node companion/src/cli.mjs models         # Real model slugs; no speculative defaults
node companion/src/cli.mjs serve --model MODEL_FROM_LIST --port 18789 --max-requests 8
```

`PDFTR_PLAN_PYTHON` can override the venv Python interpreter if needed. `PDFTR_SECRET_TOOL` may point to an absolute user-owned `secret-tool` binary if the system package is absent (for example, the Git-ignored local development copy); no system-wide package installation is required. The former `init-key` CLI command remains an alias of `check-keyring`, but **does not create or rotate an encryption key**; credentials are stored natively by Secret Service. `login` is the only command that starts the system browser and asks for plan-sharing consent. If an account is Free and does not grant that permission, normal local PDFTR provider fallbacks remain separate and explicitly labeled; the Companion must not silently switch to paid OpenAI API billing.

The server prints the path to an ephemeral **owner-only (0600) proxy API secret file**, not the secret itself. Use it only with the local PDF driver:

```sh
python3 companion/scripts/local_pdf_driver.py paper.pdf \
  --output ./translated-siwc \
  --endpoint http://127.0.0.1:18789/v1 \
  --api-key-file /path/printed/by/companion/proxy-secret \
  --check
# Remove --check only when the user explicitly wants to spend their eligible plan quota.
```

The driver expects the *full pinned PDFTR native Python image/dependencies*. The `--check` option performs validation only, with no AI inference. A full paper can require many requests: **default 8 unique inference calls per Companion process**, max 4,000 input chars per call and 30,000 total source chars. Failed calls count toward this local budget. It is NOT an estimate of remaining ChatGPT Free/Plus credit. Never auto-retry to defeat quota limits.

## Fail-closed PDF publication

Actual pinned PDFTR/BabelDOC can yield partially untranslated PDFs even after translation 403 failures. The local driver therefore snapshots the authenticated Companion `/v1/pdftr/status` counters before and after native typesetting, and refuses to publish output if ANY translation request was rejected, no translation response succeeded, or the local server restarted. It also runs PDFTR's existing Japanese/Chinese glossary and output quality checks. Originals remain untouched.

## Tests (no account, inference or secrets required)

```sh
npm --prefix companion test
companion/.venv/bin/python -m unittest discover -s companion/tests -p 'test_*.py' -q
```

New offline tests include signed-vs-forged JWT/JWKS validation, PKCE callback state and issued client ID, keyring-only persistence, owner-only host ID and interprocess refresh lock, token rotation preserving verified identity, account-scoped real model catalog, one single unsaved streamed Responses request and non-retried quota refusal using actual `chatgpt-plan-auth`, Node->Python child communication, HTTP->Python bridge, and Free/no-sharing rejection before inference.

**Earlier pinned real-PDF synthetic acceptance (2026-11-30):** One-page English scientific PDF: native engine 51 progress events, 6 synthetic inference calls, 1 cache hit, 7 successful HTTP completions, original/output radical-bar vector geometry PASS, CJK compatibility glyph count 0. With a deliberately restrictive single-call budget, the old driver incorrectly published a partial PDF; the counter-gate revision exited with failure and published nothing. The current independent Python/Node adapter is unit/integration mocked; **no live ChatGPT/OpenAI inference or full paper proof**.

## New MIT Python worker native-PDF acceptance (2026-12-01)

A fresh real-pdf integration ran the pinned `pdftr-pc-api:ja-unicode-7284846-candidate` BabelDOC container against the **genuine Node-to-Python subprocess transport**. The Python worker was a **synthetic response fixture** (no OAuth or real OpenAI calls). Actual output was published after 52 native progress events, **7 successful HTTP translation responses**, 6 unique synthetic Python inference calls and 1 cache hit (12,883 input chars). The existing JavaScript bridge's quota counters and Python native publication gate both accepted, and PyMuPDF explicitly verified the moved vector radical overbar matched the relocated radical image; drawing objects 33 vs 33. QA output: `/mnt/hdd/pdftr-mit-siwc-native-e2e-20261201/companion-mit-python-output`. Logs: `/tmp/pdftr-mit-native-python-engine-20261201.log` and `/tmp/pdftr-mit-native-python-server-20261201.log`.

This validates **transport and typesetting with mock inference only**, not actual `chatgpt-plan-auth` authentication/Free account entitlements or real Japanese specialist terminology. The separate Python tests exercise the actual MIT package's OAuth/Models/Responses code with mocked HTTP/JWKS, including one non-retried limit error and a signed-versus-forged JWT.

## December 1 local-keyring and lifecycle safety acceptance

The live Xubuntu GNOME Secret Service was reached using a **user-scoped Ubuntu `libsecret-tools` binary** extracted into the untracked `companion/.runtime/tools/` directory (no sudo, no host package installation). Both `node companion/src/cli.mjs check-keyring` and `status` passed with `PDFTR_SECRET_TOOL=/absolute/path/to/secret-tool` and `PDFTR_PLAN_PYTHON=.../.venv/bin/python`; status showed `disconnected` and `sharing=false`. The actual OS keyring successfully **stored, read back, and removed** a unique **synthetic non-OAuth** test record through the real `KeyringCredentials` code; the test then verified the entry was absent. **No real ChatGPT credentials or inference were used.** The official public OIDC discovery URI and signing JWKS endpoint were also confirmed reachable; the observed key set had four RS256/RSA signing keys at the time of testing. This confirms metadata availability, not successful real OAuth.

Optional test, which writes only a disposable per-run synthetic keyring item (and cleans it):

```sh
PDFTR_SECRET_TOOL=/absolute/path/to/secret-tool \
PDFTR_REAL_KEYRING_SMOKE=1 companion/.venv/bin/python -m unittest discover \
  -s companion/tests -p test_plan_keyring_integration.py -v
```

Extra callback regression: the OAuth loopback server now rejects unrelated `/favicon.ico` requests and wrong `state` values **without consuming the one authorization attempt**. Extra cancellation regression: a Python inference child which ignores `SIGTERM` is force-killed after a bounded grace period instead of remaining alive after its HTTP caller disconnects. Account UX now distinguishes authenticated accounts that **lack plan-sharing consent** from accounts that still need to sign in. These were observed RED then GREEN under synthetic/local tests. Inference model catalogs and real Free entitlement remain unverified.

## Pending acceptance

- The keyring reached on Xubuntu with a user-scoped binary and synthetic credentials. **Still required:** explicitly sign in through an authorized account, validating the browser callback, issued client and refresh with real consent. Validate the browser callback, issued OAuth client, refresh and cancellation in a real environment.
- Test a real **ChatGPT Free** account: OAuth scope grant, `listModels()` catalog, one explicitly authorized and capped Responses request, and whether a plan quota actually gets spent. An OSS client being installable does not automatically make Free inference available.
- Measure real output quality, Japanese WPT vocabulary, 14-page mathematical radical/vector fidelity, remaining quota, per-document budgets and account-switch handling.
- Separately design local-app onboarding for PDFTR's public Web UI; do not convert SIWC into a centrally hosted token-sharing service.

Design: `../docs/superpowers/specs/2026-12-01-pdftr-mit-siwc-plan-auth-design.md`.
