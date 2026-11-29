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
