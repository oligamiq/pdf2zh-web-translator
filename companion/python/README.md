# Local Python SIWC credential worker

This is PDFTR's independently authored security and I/O boundary around the MIT package `chatgpt-plan-auth==1.0.2`. It never vendors OpenAI's noncommercial DevKit. All OAuth credentials live only in Linux Secret Service; persistent host identity is nonsecret and owner-only. OAuth ID token signatures are checked against OpenAI's JWKS before persistence, and unverified replacement ID tokens are never saved on refresh. A local process file lock serializes token updates. No automatic Responses inference retry.

The Node Companion spawns `plan_worker.py` with `python -I` and passes one bounded JSON request on stdin; stdout emits one JSON object with a success value or sanitized code, never raw credentials or provider error bodies. The worker is not a public or hosted API. Supported commands: `check-keyring`, `login`, `status`, `models`, `infer`, `disconnect`.

Install hash-pinned dependencies in `../.venv` via `uv pip sync python/requirements-lock.txt --python .venv/bin/python --require-hashes` while in the `companion/` directory. See `../README.md` for end-user operations and release restrictions.
