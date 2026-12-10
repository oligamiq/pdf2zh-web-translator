#!/usr/bin/env bash
# Recreate the PC and the namespace-sharing VPC port-forward sidecar as one operation.
set -euo pipefail
release_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
app_root=${PDFTR_APP_ROOT:-/home/oligami/projects/pdf2zh-web-translator}
cd "$app_root"
# The legacy overlays remain the rollback source. Do not guess a newer baseline.
existing=(
  -f "$app_root/docker-compose.yml"
  -f "$app_root/docker-compose.autodeploy.yml"
  -f /mnt/hdd/projects/pdftr-ligature-fix-20261203/compose.ligature.yml
  -f /mnt/hdd/projects/pdftr-99pct-recovery-20261209/release-prod-api/compose.job-recovery.yml
  -f /mnt/hdd/projects/pdftr-gemini503-defer-20261210/release-provider503/compose.provider503.yml
)
base=(docker compose -p v2 "${existing[@]}")
candidate=(docker compose -p v2 "${existing[@]}" -f "$release_dir/compose.failclosed-ledger.yml")
new_image=pdftr-pc-api:missing-ledger-failclosed-20261210-candidate
old_image=pdftr-pc-api:gemini503-defer-20261210-candidate
for f in "$app_root/docker-compose.yml" "$app_root/docker-compose.autodeploy.yml" \
 /mnt/hdd/projects/pdftr-ligature-fix-20261203/compose.ligature.yml \
 /mnt/hdd/projects/pdftr-99pct-recovery-20261209/release-prod-api/compose.job-recovery.yml \
 /mnt/hdd/projects/pdftr-gemini503-defer-20261210/release-provider503/compose.provider503.yml; do
  test -f "$f" || { echo "Missing required pinned compose layer: $f" >&2; exit 2; }
done
for image in "$new_image" "$old_image"; do docker image inspect "$image" >/dev/null; done
actual=$(docker inspect v2-pc-api-1 --format '{{.Config.Image}}')
case "$actual" in "$old_image"|"$new_image") ;; *) echo 'Unexpected PC image, refusing replacement' >&2; exit 2;; esac
# A fresh D1 read proves no user job is queued or active before replacing the PC.
result=$(cd "$app_root/worker" && "$app_root/node_modules/.bin/wrangler" d1 execute pdf2zh-db \
 --remote --command "SELECT COUNT(*) AS active FROM jobs WHERE status IN ('running','queued') AND deleted_at IS NULL" --json)
python3 -c 'import json,sys;s=json.loads(sys.argv[1]);assert len(s)==1 and s[0]["success"] and s[0]["results"]==[{"active":0}], "Active job or D1 lookup failed"' "$result"
# Use semantic JSON health: the Worker returns HTTP 200 even when ok=false/offline.
check_public() {
 curl -fsS --max-time 8 https://pdftr.oligami.workers.dev/health/pc-api | \
  python3 -c 'import sys,json;x=json.load(sys.stdin); assert x.get("ok") is True and x.get("status")=="ok", "PC VPC unreachable"'
}
if test "$actual" = "$new_image"; then check_public; echo 'Already deployed and public VPC healthy'; exit 0; fi
rollback() {
 echo 'Restoring previous PC image and its sidecar' >&2
 "${base[@]}" up -d --no-build --no-deps --force-recreate pc-api
 "${base[@]}" up -d --no-build --no-deps --force-recreate pc-api-port-forward
}
rollback_on_error() {
 trap - ERR
 rollback || echo 'ALERT: rollback failed; inspect PC and port-forward immediately' >&2
}
trap 'rollback_on_error' ERR
"${candidate[@]}" up -d --no-build --no-deps --force-recreate pc-api
# REQUIRED: sidecar network_mode: service:pc-api resolves to an exact container ID.
# Restarting PC alone leaves socat in the old, detached network namespace.
"${candidate[@]}" up -d --no-build --no-deps --force-recreate pc-api-port-forward
# Production PC's Docker HEALTHCHECK has start_period=30s, interval=15s and
# retries=4. 15*2s falsely rolled back a healthy-but-starting PC on 2026-12-10.
# Allow at least 180s for heavy cold Python imports and shared host load.
for i in $(seq 1 45); do
 if test "$(docker inspect v2-pc-api-1 --format '{{.State.Health.Status}}')" = healthy && check_public; then
  trap - ERR
  echo 'PC, port forward, and public Worker semantic health verified'
  exit 0
 fi
 sleep 4
done
echo 'PC was not end-to-end healthy after deployment; rolling back' >&2
trap - ERR
rollback || echo 'ALERT: rollback failed; inspect PC and port-forward immediately' >&2
exit 1
