# PDFTR Japanese language and radical-bar release (2026-11-30)

Product code source: 728484636e2dd765770ed9bff51082a6158f6fce.
Native BabelDOC source: 280248c68ba0215958885f4fc89857c244f85660.
Local Docker image: pdftr-pc-api:ja-unicode-7284846-candidate
Content-addressed image ID:
sha256:075fc5c1e84253ec14dd6b3f8938914c048628258a86aaeaafed483c84beb6c2.

This release is an isolated worktree that intentionally leaves the main
source checkout's 10 preexisting uncommitted changes untouched. Do not
rebuild from that dirty checkout. Runtime configuration uses the existing
production .env passed via --env-file, and the exact production shared
/data bind. Only pc-api and its network-namespace port-forward sidecar
may be recreated; cloudflared / Worker / Gateway / D1 remain unchanged.
Both pc-api and the sidecar are excluded from automatic Watchtower
updates to avoid a surprise update breaking their shared namespace.

Acceptance prior to release: 82/82 image tests, isolated read-only
network-none HTTP 200 health, 6114 pinned Unihan candidates + 45 reviewed
technical term pairs, native 7-request math model mock and real original
11-page PDF through SiliconFlowFree with 177-term auto glossary, final
Japanese gate pass, both page2 moved and page3 static radical-vector
bars with raster ink coverage 1.0.

The previous production image digest was:
sha256:8a14187c6c6702cb2ea4c8c1b10bfdb6e8207f2a7c9dc0ee4cc5a3d1984f1478.
A local rollback tag was pinned prior to release:
pdftr-pc-api:rollback-before-ja-unicode-20261130-0102.
Private backup/override in
/mnt/hdd/pdftr-ja-quality-qa-20261129/deployment/20261130-0102

Release must be rollback guarded, verify existing /data and 8789/8081
and shared sidecar 8080, and preserve current cloudflared + watchtower
container IDs. Never perform arbitrary Cloudflare plugin/tool operations
under this release.

## Recorded production cutover and post-cutover acceptance

2026-11-30 JST, 01:03:52 release began and 01:04:26 release checks completed.
Rolled v2 pc-api and its namespace-sharing sidecar only, using preserved
local immutable image, with v2-watchtower-1 paused only during cutover.
After release the Watchtower container was unpaused and became HEALTHY.
The same v2-cloudflared-1 container remained running throughout.

Production container v2-pc-api-1:
- image tag pdftr-pc-api:ja-unicode-7284846-candidate
- immutable image sha256:075fc5c1e84253ec14dd6b3f8938914c048628258a86aaeaafed483c84beb6c2
- Docker health healthy
- host 127.0.0.1:8789/internal/healthz HTTP200 with exact code SHA
  728484636e2dd765770ed9bff51082a6158f6fce
- sidecar shared network port 8080/internal/healthz returned exact same code SHA
- port-forward network_mode references the newly created pc-api container ID
- production 23 app env keys and values matched the pre-release live container,
  with existing /mnt/hdd/pdf2zh-web/data:/data and host port 8789 preserved
- original repo's 10 user preexisting modified/untracked files all verified
  SHA256 byte-identical after cutover; original secret .env SHA256 unchanged
- original repo HEAD 1311cae untouched; this separate release worktree is
  the source and desired Compose configuration
- pc-api Watchtower false, portforward sidecar Watchtower false
- public https://pdftr.pages.dev/ GET HTTP200
- public https://pdftr.oligami.workers.dev/limits GET HTTP200, Free weekly
  shared cap remains 20000; no worker/D1/Gateway/Cloudflare plugin changes
- PC agent started; claims and reconcile requests returned HTTP200 without
  application ERROR/Traceback after restart

Full original 11-page real model Japanese PDF translation (177 glossary
entries and two distinct radical-overbar vector paths) was performed
against the exact release candidate image BEFORE production deployment.
The live public guest upload/Turnstile flow has not been exercised for
a new job during this cutover. Do not confuse direct worker read-only
health/limits access or backend-agent claims with public GUI acceptance.

Safe rollout executed by deploy-safe.sh in the private deployment folder.
The previous image remains tagged
pdftr-pc-api:rollback-before-ja-unicode-20261130-0102 and the rollback
Compose override is rollback-override.yml in that same private directory.
Both release and rollback Compose combinations were tested in dry-run,
including namespace sharing, Watchtower opt-out and all 23 environment keys.
The rollback was not needed/activated for this successful release.

Important previous script issue: scripts/install-prod-autodeploy.sh assumes
the GHCR production tag and RepoDigests[0] and is NOT suitable for local
Docker build image rollouts. Also, Compose service-level env_file .env
is resolved relative to the Compose file even if --env-file points to a
different directory; this release source worktree uses a private ignored
symlink to the existing production .env rather than copying credentials.

FINAL: PRODUCTION_DEPLOYED_VERIFIED, public job submission/download after
this particular change remains separately unverified; language accuracy
is conservatively guarded, not guaranteed for every shared-Han phrase.
