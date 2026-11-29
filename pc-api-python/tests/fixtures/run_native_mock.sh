#!/bin/sh
set -eu
echo "MOCK_TRANS_TEST_STARTED_UTC=$(date -u +%FT%TZ)"
python "$(dirname "$0")/mock_openai_server.py" >/work/mock-openai-server.log 2>&1 &
mockpid=$!
trap 'kill "$mockpid" 2>/dev/null || :; wait "$mockpid" 2>/dev/null || :' EXIT
i=0
while [ "$i" -lt 20 ]; do
 if python -c 'import json,urllib.request; print(json.load(urllib.request.urlopen("http://127.0.0.1:18111/healthz", timeout=1)))' >/dev/null 2>&1; then break; fi
 i=$((i+1))
 sleep 1
done
if [ "$i" -ge 20 ]; then
  echo MOCK_SERVER_FAILED
  cat /work/mock-openai-server.log
  exit 2
fi
echo "MOCK_SERVER_READY_AFTER=$i"
python "$(dirname "$0")/run_native_inline_math.py"
# Image counts alone cannot detect a vector radical's overbar disappearing.
# This explicit output-geometry gate must pass while line cleanup is enabled.
source_name=${PDFTR_TEST_INPUT:-source-page-2.pdf}
output_name=${PDFTR_TEST_OUTPUT:-out-pdf2zh-mock}
source_stem=${source_name%.pdf}
python "$(dirname "$0")/../verify_babeldoc_radical_overbar_pdf.py" \
  "/work/$source_name" \
  "/work/$output_name/$source_stem.no_watermark.ja.mono.pdf"
echo "MOCK_REQUEST_COUNT=$(wc -l </work/mock-openai-requests.jsonl)"
