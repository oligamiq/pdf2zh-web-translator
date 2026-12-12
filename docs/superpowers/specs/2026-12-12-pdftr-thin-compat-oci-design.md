# PDFTR ghost-footnote fix: thin-image compatibility experiment

Status: experimental packaging only. NO production deployment or reconfiguration.

## Context

The bug-fixed official multiarch PC image index is sha256:38c133e3055f72d2a060ea116b91d2947cfa146f786bd49bb12a44b0280305ab (commit 5a6f215...). Its full-image Docker ingestion on the user's shared HDD repeatedly breached mandatory global Linux PSI limits. The current production image index is sha256:44420d2a7d1313a6fe5677ced74275f761720324bbb3edcaa1867c04f8d40a92 (commit 8901a2b...). The official fixed image passed real private IEEE page-one layout/ghost regression in offline isolated normal-mode PDF generation.

Manifests show 16 layers each, 552 MB compressed. Eleven layer digests differ, including a ~417 MB pip installation layer. The requirements.txt is byte-identical and runtime app source is unchanged, but installed Python package versions cannot be assumed identical.

## Options and tradeoffs

1. Full official image import: exact main artifact, but repeatedly caused host I/O safety aborts and must not be forced.
2. Thin compatibility image (experiment): FROM old immutable image, COPY only the official new Rust native extension from the exact new image, ENV new source SHA. This reuses old layers and transfers a small addition, but is a distinct derivative requiring complete independent compatibility testing.
3. Live binary mount into the current production container: provenance and rollback problems; REJECT.

## Fail-closed acceptance gates

Dedicated experimental branch and workflow only, no main push or existing deployment workflows. CI compares all pip freeze package versions old vs new, selected runtime app source files, and Japanese CMap/glossary previous fixes. CI MUST stop on any mismatch. New Rust binary must match the officially published bytes and SHA256, Docker old base ancestry must match, and the isolated thin API must start with the new semantic Git SHA. CI pushes ONLY a separate POC tag after tests; never production or stable.

No private user IEEE PDF is uploaded to GitHub. After a successful experimental remote build, the host must independently fetch the small artifact under unchanged global I/O safety limits and run its own original private IEEE real-PDF mono/dual normal-mode E2E, original ghost regression, maths/figures/DOI/page parity, and lifecycle cleanup. Only then design a separate production rollout using that different digest with D1 active-job zero and paired PC API/sidecar rollback. Do not misrepresent the thin image as the original official main digest. If any gate fails, abandon thin variant and retain healthy old production.

## Current behavior

No original user jobs, Docker running services, old known-good image, CMap/glossary patches or source worktrees may be touched in the experiment.
