#!/usr/bin/env bash
# Reproducible release of the exact 2026-12-10 Gateway-origin classifier.
# Never recreate the PC without also rebinding the network-namespace sidecar.
set -euo pipefail
release_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
app_root=${PDFTR_APP_ROOT:-/home/oligami/projects/pdf2zh-web-translator}
cd "$app_root"
prior=(docker compose -p v2
  -f "$app_root/docker-compose.yml"
  -f "$app_root/docker-compose.autodeploy.yml"
  -f /mnt/hdd/projects/pdftr-ligature-fix-20261203/compose.ligature.yml
  -f /mnt/hdd/projects/pdftr-99pct-recovery-20261209/release-prod-api/compose.job-recovery.yml
  -f /mnt/hdd/projects/pdftr-gemini503-defer-20261210/release-provider503/compose.provider503.yml
  -f /mnt/hdd/projects/pdftr-pc-recovery-main-20261210/release-failclosed-ledger/compose.failclosed-ledger.yml
)
new=("${prior[@]}" -f "$release_dir/compose.gateway503-origin.yml")
old_image=pdftr-pc-api:missing-ledger-failclosed-20261210-candidate
new_image=pdftr-pc-api:gateway503-origin-20261210-candidate
for file in "$app_root/docker-compose.yml" "$app_root/docker-compose.autodeploy.yml" \
 /mnt/hdd/projects/pdftr-ligature-fix-20261203/compose.ligature.yml \
 /mnt/hdd/projects/pdftr-99pct-recovery-20261209/release-prod-api/compose.job-recovery.yml \
 /mnt/hdd/projects/pdftr-gemini503-defer-20261210/release-provider503/compose.provider503.yml \
 /mnt/hdd/projects/pdftr-pc-recovery-main-20261210/release-failclosed-ledger/compose.failclosed-ledger.yml \
 "$release_dir/compose.gateway503-origin.yml"; do
 test -f "$file" || { echo "Missing release overlay: $file" >&2; exit 2; }
done
for image in "$old_image" "$new_image"; do docker image inspect "$image" >/dev/null; done
current=$(docker inspect v2-pc-api-1 --format '{{.Config.Image}}')
case "$current" in "$old_image"|"$new_image") ;; *) echo 'Unknown PC image: refusing replacement' >&2; exit 2;; esac
check_public() {
 curl -fsS --max-time 8 https://pdftr.oligami.workers.dev/health/pc-api | \
  python3 -c 'import json,sys;x=json.load(sys.stdin);assert x.get("ok") is True and x.get("status")=="ok", "Public VPC PC not reachable"'
}
check_sidecar_namespace() {
 local pc_id side_mode
 pc_id=$(docker inspect v2-pc-api-1 --format '{{.Id}}')
 side_mode=$(docker inspect v2-pc-api-port-forward-1 --format '{{.HostConfig.NetworkMode}}')
 test "$side_mode" = "container:$pc_id"
}
# Idempotent mode is read-only, even if real jobs are currently running.
if test "$current" = "$new_image"; then
 test "$(docker inspect v2-pc-api-1 --format '{{.State.Health.Status}}')" = healthy
 check_sidecar_namespace
 check_public
 echo 'Already deployed: correct image, PC healthy, sidecar rebound, public Worker semantic health OK'
 exit 0
fi
# Fail closed when remote D1 is unavailable; no user jobs may be interrupted.
result=$(cd "$app_root/worker" && "$app_root/node_modules/.bin/wrangler" d1 execute pdf2zh-db \
 --remote --command "SELECT COUNT(*) AS active FROM jobs WHERE status IN ('running','queued') AND deleted_at IS NULL" --json)
python3 -c 'import json,sys;r=json.loads(sys.argv[1]);assert len(r)==1 and r[0]["success"] and r[0]["results"]==[{"active":0}], "Active user job or D1 query failed"' "$result"
check_public
rollback() {
 trap - ERR
 echo 'ROLLBACK: restoring previous PC image AND namespace-sharing sidecar' >&2
 "${prior[@]}" up -d --no-build --no-deps --force-recreate pc-api || \
  echo 'ALERT: failed to restore previous PC image' >&2
 "${prior[@]}" up -d --no-build --no-deps --force-recreate pc-api-port-forward || \
  echo 'ALERT: failed to restore previous PC sidecar' >&2
}
trap rollback ERR
"${new[@]}" up -d --no-build --no-deps --force-recreate pc-api
"${new[@]}" up -d --no-build --no-deps --force-recreate pc-api-port-forward
# Actual Docker HEALTHCHECK has 30s start_period + 15s interval * 4 retries.
# An earlier 30s wait falsely rolled back a correct but still-starting service.
# Bound cold-start grace at 180s; never accept primary container health alone.
for i in $(seq 1 45); do
 if test "$(docker inspect v2-pc-api-1 --format '{{.State.Health.Status}}')" = healthy && \
    check_sidecar_namespace && check_public; then
  trap - ERR
  echo 'DEPLOY VERIFIED: correct image, PC healthy, sidecar namespace and public path OK'
  exit 0
 fi
 sleep 4
done
trap - ERR
rollback
exit 1
