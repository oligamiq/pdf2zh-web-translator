# PDFTR production release policy — host-managed and fail-closed

## Why main-push CI does not deploy

As of 2026-12-11, production `v2-pc-api-1` is pinned to a locally
verified image built from multiple release overlays. Its Watchtower
`com.centurylinklabs.watchtower.enable` label is **false** even though
`docker-compose.autodeploy.yml` is an available legacy template with a
`true` label. The public PC API's `v2-pc-api-port-forward-1` uses
`network_mode: service:pc-api` and must be recreated when the PC API
container changes. Changing only the `production` tag in GHCR cannot
perform this coupled rollout.

The earlier GitHub main-push pipeline would retag an image, then poll for
its Git SHA until timeout while the pinned host continued serving the
previous build. Retagging `stable` or executing the GHCR rollback did
not restore or update the pinned host image. Switching Watchtower on
would risk orphaning the namespace-sharing sidecar or replacing verified
99% recovery, provider-503 and fail-closed patches with an unrelated
build. **Do not enable unattended Watchtower deployments** without a
separate, tested sidecar-safe release design.

## CI and release separation

- Every `main` push runs build and test, and publishes a digest-addressed
  candidate PC image. A successful Main Pipeline means *candidate CI
  passed*, **not** that production has been deployed. Its release-policy
  job records this distinction in `GITHUB_STEP_SUMMARY`.
- No Worker, PC API or frontend is deployed by the main-push pipeline.
  No `production` or `stable` GHCR tag is promoted, no D1 records are
  modified and no paid Gemini translation smoke is launched there.
- The former `deploy-backend.yml` callable intentionally fails closed
  to prevent an unreviewed caller reactivating Watchtower assumptions.
- `docker-compose.autodeploy.yml` and its installer remain *legacy
  templates*, not evidence of the running host configuration. Do not
  call `scripts/install-prod-autodeploy.sh` against the current stack.

## Safe host-managed release (new image)

1. From an isolated, clean source worktree, compare the exact candidate
   image with **all** fixes in the currently verified local image, not
   merely with the latest Git commit. Document every missing patch.
2. Before changing a live container, verify public Worker PC health
   (`ok: true`, `status: ok`), inspect the current image/digest,
   Compose file stack, `/data` mount and port-forward sidecar network
   mode, and prove D1 has zero active running/queued, nondeleted jobs.
   If any check fails, refuse the update.
3. Construct a release-specific Docker Compose overlay and scripted
   rollback from the current image and all existing overlays. The
   `release-gateway503-origin/redeploy.sh` script is an example for the
   *2026-12-10 image only*, not a generic replacement command.
4. Recreate PC API **and** `pc-api-port-forward` with the same Compose
   overlay stack. Wait for real Docker health (including cold-start
   grace), verify sidecar's network mode equals `container:<new-PC-ID>`
   and validate semantic public Worker health, not HTTP 200 alone.
5. On failed validation, restore the prior PC image **and** recreate
   the paired sidecar; verify the external Worker health again. Retain
   previous image and rollback instructions until acceptance completes.
6. Roll out Worker/frontend only after checking API compatibility and
   their own deployment/rollback procedures. Verify release SHA,
   runtime behavior, and output PDFs before declaring production ready.

Never mutate the shared DSH Gemini Gateway 0% candidate, live user jobs,
secrets, or quota bindings as part of this CI policy fix. The real
Gemini Japanese translated/bilingual PDF acceptance remains separately
**unverified** until upstream HTTP 503 changes; do not infer success
from an otherwise green build.
