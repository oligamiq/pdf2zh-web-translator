import os
import fcntl
import hashlib
import glob
import json
import uuid
import shutil
import asyncio
from contextlib import aclosing
import logging
import re
import secrets
import time
import unicodedata
from urllib.parse import quote
from typing import Optional, Dict, Any
from zipfile import ZipFile

from fastapi import FastAPI, Request, HTTPException, BackgroundTasks, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
import httpx
import aiofiles

from pdf2zh_next.high_level import SettingsModel
from translated_pdf_input import AlreadyTranslatedPDFError, reject_previously_translated_pdf
from translation_language_quality import validate_translation_language
from numeric_translation_prompt import with_numeric_fidelity_prompt
from wpt_terminology import glossary_for_translation
from native_translation_lifecycle import (
    managed_translation_stream as do_translate_async_stream, native_writer_active,
    quota_interruptible_stream, bounded_native_progress_stream, terminate_current_native_children
)
import math
from router import handle_router_request, ROUTER_STATES
from quota_defer import quota_wait_for_state, request_quota_deferral, gemini_failed_segment_count, router_cache_model
from recovery_policy import choose_engine_types, should_recover_router_attempt, next_attempt_epoch
from job_cache_archive import (
    archive_expiry_for_claim, archive_job_cache, restore_job_cache,
    purge_job_cache, sweep_expired_archives, scrub_stale_router_cache,
)

app = FastAPI()

def router_bearer_token(request: Request) -> str | None:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    token = auth[7:].strip()
    return token or None

@app.api_route("/router/{job_id}/v1/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "HEAD", "PATCH"])
async def router_proxy(job_id: str, path: str, request: Request):
    return await handle_router_request(job_id, request, router_bearer_token(request))

@app.api_route("/router/{job_id}/v1", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "HEAD", "PATCH"])
async def router_proxy_root(job_id: str, request: Request):
    return await handle_router_request(job_id, request, router_bearer_token(request))
logger = logging.getLogger("pc-api-python")
logging.basicConfig(level=logging.INFO)

WAKE_EVENT = asyncio.Event()
# Current-worker process job lifecycle. Deletion must never acknowledge while
# a translator may still write plaintext, PDFs or encrypted cache.
ACTIVE_JOB_IDS: set[str] = set()
ACTIVE_JOB_DONE: dict[str, asyncio.Event] = {}
CANCEL_REQUESTED: set[str] = set()
CLAIM_IN_FLIGHT = False
ACTIVE_UPLOAD_IDS: set[str] = set()


DATA_DIR = "/data"
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
OUTPUT_DIR = os.path.join(DATA_DIR, "outputs")
LOG_DIR = os.path.join(DATA_DIR, "logs")
WORK_DIR = os.path.join(DATA_DIR, "work")
JOB_CACHE_ARCHIVE_DIR = os.path.join(DATA_DIR, "cache", "pdftr-job-archives")
ENGINE_CACHE_DB = os.path.join(os.path.expanduser("~"), ".cache", "pdf2zh_next", "cache.v1.db")

for d in [UPLOAD_DIR, OUTPUT_DIR, LOG_DIR, WORK_DIR]:
    os.makedirs(d, exist_ok=True)

JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

def validate_job_id(job_id: str) -> str:
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(status_code=400, detail="invalid_job_id")
    return job_id

def sanitize_download_basename(value: str) -> str:
    name = os.path.basename(str(value or "translated").replace("\\", "/"))
    name = re.sub(r'[\x00-\x1f\x7f/\\";:]', "_", name).strip(" .")
    if name.lower().endswith(".pdf"):
        name = name[:-4].rstrip(" .")
    return (name or "translated")[:120]

def content_disposition(disposition: str, filename: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode("ascii")
    ascii_name = re.sub(r"[^A-Za-z0-9._ -]", "_", ascii_name).strip(" .") or "download"
    ascii_name = ascii_name[:160]
    encoded = quote(filename, safe="")
    return f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded}"

class LLMSettings(BaseModel):
    source: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None

@app.middleware("http")
async def verify_secret(request: Request, call_next):
    if request.url.path.startswith("/router/") or request.url.path == "/internal/healthz":
        return await call_next(request)

    secret = os.environ.get("PROXY_SECRET")
    if not secret:
        logger.error("PROXY_SECRET is not configured; refusing internal request")
        return Response(status_code=503, content="Proxy authentication is not configured")

    provided = request.headers.get("X-Proxy-Secret") or ""
    if not secrets.compare_digest(provided, secret):
        logger.warning(f"proxy secret rejected: path={request.url.path}")
        return Response(status_code=403, content="Forbidden")
    response = await call_next(request)
    return response

@app.get("/internal/healthz")
async def healthz():
    return JSONResponse({
        "status": "ok",
        "git_sha": os.environ.get("GIT_SHA", "unknown"),
        "image_digest": os.environ.get("IMAGE_DIGEST", "unknown"),
        "version": os.environ.get("APP_VERSION", "unknown")
    }, status_code=200)

@app.post("/internal/wake")
async def wake_agent():
    WAKE_EVENT.set()
    return Response("Waked", status_code=200)

def deletion_fence_path(job_id: str) -> str:
    # No filename, PDF, credential or raw job ID is retained here.
    return os.path.join(UPLOAD_DIR, ".deleted", hashlib.sha256(job_id.encode()).hexdigest())

def deletion_fenced(job_id: str) -> bool:
    try:
        os.lstat(deletion_fence_path(job_id))
        return True
    except FileNotFoundError:
        return False

def persist_deletion_fence(job_id: str) -> None:
    path = deletion_fence_path(job_id)
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    for directory_path in (directory, UPLOAD_DIR):
        fd = os.open(directory_path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

@app.put("/internal/files/{job_id}/input")
async def put_input(job_id: str, request: Request):
    validate_job_id(job_id)
    if deletion_fenced(job_id) or job_id in ACTIVE_JOB_IDS or job_id in ACTIVE_UPLOAD_IDS:
        return JSONResponse({"error": "upload_not_allowed"}, status_code=409)
    ACTIVE_UPLOAD_IDS.add(job_id)
    job_upload_dir = os.path.join(UPLOAD_DIR, job_id)
    input_path = os.path.join(job_upload_dir, "input.pdf")
    part_path = os.path.join(job_upload_dir, ".input.part")
    try:
        os.makedirs(job_upload_dir, exist_ok=True)
        if os.path.lexists(input_path):
            return JSONResponse({"error": "input_already_exists"}, status_code=409)
        logger.info("received input upload: job_id=%s", job_id)
        async with aiofiles.open(part_path, 'wb') as out_file:
            async for chunk in request.stream():
                if deletion_fenced(job_id):
                    return JSONResponse({"error": "upload_cancelled"}, status_code=409)
                await out_file.write(chunk)
            await out_file.flush()
            os.fsync(out_file.fileno())
        # No await between the last fence check and atomic publication.
        if deletion_fenced(job_id):
            return JSONResponse({"error": "upload_cancelled"}, status_code=409)
        os.replace(part_path, input_path)
        fd = os.open(job_upload_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return Response(status_code=200)
    finally:
        try:
            os.unlink(part_path)
        except FileNotFoundError:
            pass
        finally:
            ACTIVE_UPLOAD_IDS.discard(job_id)

@app.get("/internal/jobs/{job_id}/log")
async def get_log(job_id: str, offset: int = 0, limit: int = 65536):
    validate_job_id(job_id)
    log_path = os.path.join(LOG_DIR, f"{job_id}.log")
    if not os.path.exists(log_path):
        return JSONResponse({"data": "", "next_offset": 0})
    
    with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        
        offset = min(offset, size)
        read_len = min(limit, size - offset)
        
        f.seek(offset)
        data = f.read(read_len)
        return JSONResponse({"data": data, "next_offset": offset + len(data)})

@app.get("/internal/jobs/{job_id}/download")
async def download_output(job_id: str, type: str = "zip", filename: str = "translated"):
    validate_job_id(job_id)
    dir_path = os.path.join(OUTPUT_DIR, job_id)
    
    pdfs = glob.glob(os.path.join(dir_path, "*.pdf"))
    if not pdfs:
        return JSONResponse({"error": "no_output_pdf"}, status_code=409)
    
    if type in ("dual", "mono"):
        target_suffix = f"{type}.pdf"
        target_pdf = None
        for p in pdfs:
            if target_suffix in p.lower() or f"_{type}" in p.lower() or f"-{type}" in p.lower():
                target_pdf = p
                break
        if not target_pdf:
            target_pdf = pdfs[0]
            
        base_name = sanitize_download_basename(filename)
        real_filename = f"{base_name}_{type}.pdf"
        # ASCII header plus RFC 5987 filename* keeps Japanese/non-ASCII names valid.
        headers = {"Content-Disposition": content_disposition("inline", real_filename)}
        return FileResponse(target_pdf, media_type="application/pdf", headers=headers)
    
    base_name = sanitize_download_basename(filename)
    zip_name = f"{base_name}.zip"
    zip_path = os.path.join(WORK_DIR, f"{job_id}.zip")
    with ZipFile(zip_path, 'w') as zipf:
        for root, dirs, files in os.walk(dir_path):
            for file in files:
                file_path = os.path.join(root, file)
                arcname = file
                lower_file = file.lower()
                
                # Check for dual/mono to rename cleanly
                if "dual" in lower_file and lower_file.endswith(".pdf"):
                    arcname = f"{base_name}_dual.pdf"
                elif "mono" in lower_file and lower_file.endswith(".pdf"):
                    arcname = f"{base_name}_mono.pdf"
                elif lower_file.startswith("input"):
                    arcname = file.replace("input", base_name, 1)
                    
                zipf.write(file_path, arcname)
                
    headers = {"Content-Disposition": content_disposition("attachment", zip_name)}
    return FileResponse(zip_path, media_type="application/zip", headers=headers)

@app.post("/internal/files/{job_id}/delete")
async def delete_job(job_id: str):
    validate_job_id(job_id)
    # A claim may already have committed in D1 but not yet reached this agent.
    # Refuse cleanup until the claim response has been registered locally.
    if CLAIM_IN_FLIGHT:
        CANCEL_REQUESTED.add(job_id)
        return JSONResponse({"error": "claim_in_flight"}, status_code=409)
    try:
        persist_deletion_fence(job_id)
    except OSError:
        logger.exception("Failed to persist private deletion fence")
        return JSONResponse({"error": "deletion_fence_failed"}, status_code=503)
    if job_id in ACTIVE_UPLOAD_IDS:
        return JSONResponse({"error": "upload_active_cancellation_requested"}, status_code=409)
    if job_id in ACTIVE_JOB_IDS:
        CANCEL_REQUESTED.add(job_id)
        state = ROUTER_STATES.get(job_id)
        if state is not None:
            state["cancel_requested"] = True
        done_event = ACTIVE_JOB_DONE.get(job_id)
        if done_event is not None:
            try:
                await asyncio.wait_for(done_event.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                pass
        if job_id in ACTIVE_JOB_IDS:
            return JSONResponse({"error": "job_active_cancellation_requested"}, status_code=409)
    if native_writer_active():
        return JSONResponse({"error": "native_writer_still_active"}, status_code=409)
    try:
        purge_job_cache(job_id, ENGINE_CACHE_DB, JOB_CACHE_ARCHIVE_DIR)
    except Exception:
        logger.exception("Failed to remove private job translation cache")
        return JSONResponse({"error": "cache_cleanup_failed"}, status_code=503)
    try:
        for d in [UPLOAD_DIR, OUTPUT_DIR, WORK_DIR]:
            path = os.path.join(d, job_id)
            try:
                shutil.rmtree(path)
            except FileNotFoundError:
                if os.path.lexists(path):
                    raise
            if os.path.lexists(path):
                raise OSError("job directory remains after cleanup")
        for path in (os.path.join(WORK_DIR, f"{job_id}.zip"),
                     os.path.join(LOG_DIR, f"{job_id}.log")):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            if os.path.lexists(path):
                raise OSError("job file remains after cleanup")
    except OSError:
        logger.exception("Failed to remove private job files")
        return JSONResponse({"error": "file_cleanup_failed"}, status_code=503)
    ROUTER_STATES.pop(job_id, None)
    CANCEL_REQUESTED.discard(job_id)
    return Response(status_code=200)

async def run_job(job_id: str, llm_settings: dict = None):
    validate_job_id(job_id)
    input_path = os.path.join(UPLOAD_DIR, job_id, "input.pdf")
    output_dir = os.path.join(OUTPUT_DIR, job_id)
    log_path = os.path.join(LOG_DIR, f"{job_id}.log")
    work_dir = os.path.join(WORK_DIR, job_id)
    
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    
    with open(log_path, 'w') as f:
        f.write(f"Starting job {job_id}\n")
    
    llm = llm_settings or {}
    service = llm.get("source") or os.environ.get("PDF2ZH_TRANSLATOR_SERVICE", "openaicompatible")
    model = llm.get("model") or os.environ.get("PDF2ZH_OPENAI_COMPATIBLE_MODEL", "")
    base_url = llm.get("base_url") or os.environ.get("PDF2ZH_OPENAI_COMPATIBLE_BASE_URL", "")
    api_key = llm.get("api_key") or os.environ.get("PDF2ZH_OPENAI_COMPATIBLE_API_KEY", "")
    
    service_lower = service.lower()
    service_map = {
        "openaicompatible": "OpenAICompatible",
        "openai": "OpenAI",
        "deepseek": "DeepSeek",
        "gemini": "Gemini"
    }
    engine_type = service_map.get(service_lower, "OpenAICompatible")
    
    translate_engine_settings = {"translate_engine_type": engine_type}
    if engine_type == "OpenAICompatible":
        translate_engine_settings["openai_compatible_model"] = model
        translate_engine_settings["openai_compatible_base_url"] = base_url
        translate_engine_settings["openai_compatible_api_key"] = api_key
    elif engine_type == "OpenAI":
        translate_engine_settings["openai_model"] = model
        translate_engine_settings["openai_base_url"] = base_url
        translate_engine_settings["openai_api_key"] = api_key
    elif engine_type == "DeepSeek":
        translate_engine_settings["deepseek_model"] = model
        translate_engine_settings["deepseek_api_key"] = api_key
    elif engine_type == "Gemini":
        translate_engine_settings["gemini_model"] = model
        translate_engine_settings["gemini_api_key"] = api_key
        
    lang_in = llm.get("lang_in", "en")
    lang_out = llm.get("lang_out", "ja")
    watermark_output_mode = llm.get("watermark_output_mode", "no_watermark")

    settings = SettingsModel(
        translation=with_numeric_fidelity_prompt({"lang_in": lang_in, "lang_out": lang_out, "output": output_dir}),
        pdf={"watermark_output_mode": watermark_output_mode},
        translate_engine_settings=translate_engine_settings
    )
    
    # Run async stream and log
    try:
        async with aclosing(do_translate_async_stream(settings, input_path)) as events:
            async for event in events:
                if job_id in CANCEL_REQUESTED:
                    break
                with open(log_path, 'a') as f:
                    f.write(f"event: {event}\n")
        if job_id not in CANCEL_REQUESTED:
            validate_translation_language(input_path, output_dir, lang_out)
    except Exception as e:
        logger.exception(f"Job {job_id} failed")
        with open(log_path, 'a') as f:
            f.write(f"Exception: {str(e)}\n")

async def run_manual_job(job_id: str):
    try:
        if job_id not in CANCEL_REQUESTED and not deletion_fenced(job_id):
            await run_job(job_id)
    finally:
        ACTIVE_JOB_IDS.discard(job_id)
        try:
            if job_id in CANCEL_REQUESTED or deletion_fenced(job_id):
                await delete_job(job_id)
        finally:
            done = ACTIVE_JOB_DONE.pop(job_id, None)
            if done is not None:
                done.set()

@app.post("/internal/jobs/{job_id}/run")
async def trigger_run(job_id: str, background_tasks: BackgroundTasks):
    validate_job_id(job_id)
    # This legacy path is only available in explicitly manual/test mode.
    # Managed production work must enter through the durable D1 queue.
    if os.environ.get("PC_AGENT_AUTOSTART") != "false":
        return JSONResponse({"error": "managed_agent_enabled"}, status_code=409)
    if (deletion_fenced(job_id) or ACTIVE_JOB_IDS or native_writer_active()
            or job_id in ACTIVE_UPLOAD_IDS
            or not os.path.isfile(os.path.join(UPLOAD_DIR, job_id, "input.pdf"))):
        return JSONResponse({"error": "job_not_runnable"}, status_code=409)
    ACTIVE_JOB_IDS.add(job_id)
    ACTIVE_JOB_DONE[job_id] = asyncio.Event()
    background_tasks.add_task(run_manual_job, job_id)
    return Response(status_code=202)

async def agent_loop():
    global CLAIM_IN_FLIGHT
    worker_api = os.environ.get("WORKER_API_BASE_URL", "").rstrip("/")
    if os.environ.get("PC_AGENT_MODE") == "mock" and os.environ.get("WORKER_API_BASE_URL_MOCK"):
        worker_api = os.environ.get("WORKER_API_BASE_URL_MOCK").rstrip("/")
        
    agent_token = os.environ.get("AGENT_TOKEN")
    worker_id = os.environ.get("WORKER_ID", "pc-agent-python-1")
    
    if not worker_api or not agent_token:
        logger.info("Agent loop disabled (missing WORKER_API_BASE_URL or AGENT_TOKEN)")
        return
        
    logger.info(f"Agent loop started, polling: {worker_api}")
    try:
        scrubbed = scrub_stale_router_cache(ENGINE_CACHE_DB)
        if scrubbed:
            logger.info("Scrubbed %d stale plaintext router cache rows on agent start", scrubbed)
    except Exception as exc:
        # Cache persistence is opt-in; no cache should prevent ordinary
        # conversion, but never pretend an unsuccessful scrub occurred.
        logger.warning("Startup translation cache scrub failed: %s", type(exc).__name__)

    reconciliation_cursor = ""
    async with httpx.AsyncClient(timeout=30.0) as client:
        while True:
            WAKE_EVENT.clear()
            try:
                sweep_expired_archives(JOB_CACHE_ARCHIVE_DIR, int(time.time()))
            except Exception as exc:
                logger.warning("PDFTR cache expiry sweep failed: %s", type(exc).__name__)
            while True:
                current_claim_id = None
                try:
                    try:
                        reconciliation = await client.post(
                            f"{worker_api}/agent/reconcile-deletions",
                            json={"worker_id": worker_id, "cursor": reconciliation_cursor},
                            headers={"Authorization": f"Bearer {agent_token}"}
                        )
                        if reconciliation.status_code == 200:
                            reconciliation_cursor = reconciliation.json().get("next_cursor", "")
                        else:
                            logger.warning("Deletion reconciliation HTTP %d", reconciliation.status_code)
                    except Exception as exc:
                        logger.warning("Deletion reconciliation deferred: %s", type(exc).__name__)
                    if native_writer_active():
                        logger.warning("Previous native translation child still active; deferring claim")
                        break
                    CLAIM_IN_FLIGHT = True
                    try:
                        resp = await client.post(
                            f"{worker_api}/agent/claim",
                            json={"worker_id": worker_id},
                            headers={"Authorization": f"Bearer {agent_token}"}
                        )
                        if resp.status_code != 200:
                            break
                        job = resp.json().get("job")
                        if not job:
                            break
                        job_id = job["id"]
                        current_claim_id = job_id
                        ACTIVE_JOB_IDS.add(job_id)
                        ACTIVE_JOB_DONE[job_id] = asyncio.Event()
                    finally:
                        CLAIM_IN_FLIGHT = False
                    logger.info(f"Claimed job: {job_id}")

                    cache_secret = os.environ.get("PDFTR_TRANSLATION_CACHE_KEY_HEX", "")
                    cache_expiry = (archive_expiry_for_claim(job, int(time.time()))
                                    if cache_secret else None)
                    if cache_secret and cache_expiry is not None:
                        try:
                            restored = restore_job_cache(
                                job_id, int(time.time()), cache_secret,
                                ENGINE_CACHE_DB, JOB_CACHE_ARCHIVE_DIR,
                            )
                            if restored:
                                logger.info("Restored %d encrypted cached segments for job %s", restored, job_id)
                        except Exception as exc:
                            logger.warning("Job %s encrypted cache restore skipped: %s",
                                           job_id, type(exc).__name__)

                    error = None
                    from collections import deque
                    log_tail = deque(maxlen=100)
                
                    async def report_progress(percent, phase, message, status="running", error_msg=None, active_provider_name=None, execution_metadata=None, **kwargs):
                        payload = {
                            "status": status,
                            "progress_percent": percent,
                            "progress_phase": phase,
                            "progress_message": message
                        }
                        if execution_metadata:
                            payload["execution_metadata"] = execution_metadata
                        if active_provider_name:
                            payload["active_provider_name"] = active_provider_name
                        if error_msg:
                            payload["error_message"] = error_msg
                        
                        passed_log_tail = kwargs.get("log_tail")
                        if passed_log_tail is not None:
                            if isinstance(passed_log_tail, list):
                                text = "\n".join(passed_log_tail)
                            else:
                                text = str(passed_log_tail)
                            
                            if len(text) > 4000:
                                payload["log_tail"] = text[:400] + "\n...[truncated]...\n" + text[-3500:]
                            else:
                                payload["log_tail"] = text
                        elif error_msg:
                            text = "\n".join(log_tail)
                            if len(text) > 4000:
                                payload["log_tail"] = text[:400] + "\n...[truncated]...\n" + text[-3500:]
                            else:
                                payload["log_tail"] = text
                    
                        try:
                            response = await client.post(
                                f"{worker_api}/agent/jobs/{job_id}/progress",
                                json=payload,
                                headers={"Authorization": f"Bearer {agent_token}"}
                            )
                            response.raise_for_status()
                        except Exception as e:
                            logger.warning(f"Failed to report progress: {e}")

                    async def report_attempt(provider_snapshot_id, provider_order, display_name, model, status, http_status=None, error_message=None):
                        payload = {
                            "provider_snapshot_id": provider_snapshot_id,
                            "provider_order": provider_order,
                            "display_name": display_name,
                            "model": model,
                            "status": status,
                            "http_status": http_status,
                            "error_message": error_message
                        }
                        try:
                            response = await client.post(
                                f"{worker_api}/agent/jobs/{job_id}/attempts",
                                json=payload,
                                headers={"Authorization": f"Bearer {agent_token}"}
                            )
                            response.raise_for_status()
                        except Exception as e:
                            logger.warning(f"Failed to report attempt: {e}")

                    def normalize_progress(value):
                        if value is None:
                            return None
                        try:
                            v = float(value)
                        except Exception:
                            return None
                        if not math.isfinite(v):
                            return None
                        return max(0.0, min(100.0, v))

                    def iter_exception_chain(exc, seen=None):
                        if seen is None:
                            seen = set()
                        if exc is None or id(exc) in seen:
                            return
                        seen.add(id(exc))
                        yield exc
                        
                        yield from iter_exception_chain(getattr(exc, "__cause__", None), seen)
                        yield from iter_exception_chain(getattr(exc, "__context__", None), seen)
                        
                        if type(exc).__name__ == "RetryError" and hasattr(exc, "last_attempt"):
                            attempt = exc.last_attempt
                            if hasattr(attempt, "exception"):
                                yield from iter_exception_chain(attempt.exception(), seen)
                        
                        if hasattr(exc, "exceptions"):
                            for e in exc.exceptions:
                                yield from iter_exception_chain(e, seen)

                    def extract_http_status_error(exc):
                        for e in iter_exception_chain(exc):
                            if isinstance(e, httpx.HTTPStatusError):
                                return e
                            if type(e).__name__ == "APIStatusError" and getattr(type(e).__module__, "", "").startswith("openai"):
                                return e
                        return None

                    async def report_provider_stats(provider_id, http_status, error_msg):
                        if not provider_id:
                            return
                        payload = {"stats": [{
                            "provider_snapshot_id": provider_id,
                            "total_requests": 1,
                            "success_count": 0,
                            "failure_count": 1,
                            "last_http_status": http_status,
                            "last_error": error_msg,
                            "rate_limit_count": 1 if http_status == 429 else 0
                        }]}
                        try:
                            response = await client.post(
                                f"{worker_api}/agent/jobs/{job_id}/provider_stats",
                                json=payload,
                                headers={"Authorization": f"Bearer {agent_token}"}
                            )
                            response.raise_for_status()
                        except Exception as e:
                            logger.warning(f"Failed to report provider stats: {e}")

                    try:
                        await report_progress(5, "claimed", "Job claimed")
                    
                        provider_snapshots = job.get("provider_snapshots")
                        if not provider_snapshots:
                            llm_settings = job.get("llm_settings", {})
                            provider_snapshots = [{
                                "id": None,
                                "display_name": "Legacy",
                                "provider_type": llm_settings.get("source"),
                                "base_url": llm_settings.get("base_url"),
                                "model": llm_settings.get("model"),
                                "api_key": llm_settings.get("api_key"),
                                "priority": 1
                            }]
                        
                        input_path = os.path.join(UPLOAD_DIR, job_id, "input.pdf")
                        output_dir = os.path.join(OUTPUT_DIR, job_id)
                        log_path = os.path.join(LOG_DIR, f"{job_id}.log")
                    
                        os.makedirs(output_dir, exist_ok=True)

                        # Reject inputs already produced by BabelDOC before choosing
                        # a provider. Preserve a user-visible, actionable error.
                        reject_previously_translated_pdf(input_path, log_path)

                        lang_in = job.get("lang_in", "en")
                        lang_out = job.get("lang_out", "ja")
                        watermark_output_mode = job.get("watermark_output_mode", "no_watermark")
                    
                        job_success = False
                        final_error_str = "All providers failed."
                        quota_wait_seconds = None
                        quota_defer_reason = "quota_exhausted"
                        
                        from router import ROUTER_STATES
                        router_token = secrets.token_urlsafe(32)
                        ROUTER_STATES[job_id] = {
                            "token": router_token,
                            "quota_defer_event": asyncio.Event(),
                            "providers": provider_snapshots,
                            "stats": {},
                            "consecutive_router_failures": 0,
                            "active_provider_name": provider_snapshots[0].get("display_name") if provider_snapshots else "Unknown"
                        }
                        
                        engines_to_try = []
                        enable_native_fallback = os.getenv(
                            "PDFTR_ENABLE_NATIVE_SILICONFLOW_FALLBACK", "0"
                        ) == "1"
                        allowed_engines = choose_engine_types(
                            provider_snapshots, enable_native_fallback=enable_native_fallback
                        )
                        for provider in provider_snapshots:
                            if provider.get("provider_type") == "siliconflow_free":
                                if "SiliconFlowFree" not in allowed_engines:
                                    logger.info(
                                        "Skipping unreliable native free fallback for job %s; "
                                        "router recovery will be bounded", job_id
                                    )
                                    continue
                                engines_to_try.append({
                                    "engine_config": {"translate_engine_type": "SiliconFlowFree"},
                                    "display_name": provider.get("display_name"),
                                    "id": provider.get("id"),
                                    "model": provider.get("model"),
                                    "provider_type": "siliconflow_free"
                                })
                            else:
                                # We only add the router ONCE. The router handles all HTTP providers.
                                if not any(e["engine_config"].get("translate_engine_type") == "OpenAICompatible" for e in engines_to_try):
                                    engines_to_try.append({
                                        "engine_config": {
                                            "translate_engine_type": "OpenAICompatible",
                                            "openai_compatible_model": router_cache_model(job_id),
                                            "openai_compatible_base_url": f"{os.environ.get('PC_API_INTERNAL_BASE_URL', 'http://127.0.0.1:8081')}/router/{job_id}/v1",
                                            "openai_compatible_api_key": router_token
                                        },
                                        "display_name": provider.get("display_name"),
                                        "id": provider.get("id"),
                                        "model": provider.get("model"),
                                        "provider_type": "router_mixed"
                                    })

                        await report_progress(10, "preparing", "Preparing translation engines")

                        last_progress_time = asyncio.get_event_loop().time()
                        last_progress_percent = 15
                        last_attempt_epoch = 0
                        
                        from collections import deque
                        log_tail = deque(maxlen=100)

                        for engine_idx, engine_info in enumerate(engines_to_try):
                            if native_writer_active():
                                raise RuntimeError("Previous native translation child still active")
                            if job_id in CANCEL_REQUESTED:
                                raise RuntimeError("Job cancellation requested before translation engine")
                            if job_success:
                                break

                            translate_engine_settings = engine_info["engine_config"]
                            translation_config = {
                                "lang_in": lang_in,
                                "lang_out": lang_out,
                                "output": output_dir,
                            }
                            glossary = glossary_for_translation(input_path, lang_in, lang_out)
                            if glossary is not None:
                                translation_config["glossaries"] = str(glossary)
                            settings = SettingsModel(
                                translation=with_numeric_fidelity_prompt(translation_config),
                                pdf={"watermark_output_mode": watermark_output_mode},
                                translate_engine_settings=translate_engine_settings
                            )

                            display_name = engine_info.get("display_name") or "Unknown"
                            state = ROUTER_STATES.get(job_id)
                            if state is not None:
                                state["active_provider_name"] = display_name
                            # Progress is monotonic within one translation pass, not
                            # across a failed pass and the next engine/recovery pass.
                            last_progress_percent = 0
                            last_progress_time = asyncio.get_event_loop().time()
                            last_attempt_epoch = next_attempt_epoch(last_attempt_epoch)
                            await report_progress(
                                0,
                                "retrying" if engine_idx > 0 else "starting",
                                f"Attempt {engine_idx + 1}: {display_name}",
                                active_provider_name=display_name,
                                execution_metadata={
                                    "attempt_epoch": last_attempt_epoch,
                                    "attempt_number": engine_idx + 1,
                                },
                            )

                            await report_attempt(
                                engine_info.get("id"),
                                engine_idx + 1,
                                display_name,
                                engine_info.get("model"),
                                "running",
                            )
                            stream_started = False
                            finish_received = False

                            engine_type_val = translate_engine_settings.get("translate_engine_type")
                            route_val = 'router' if engine_type_val == 'OpenAICompatible' else 'pdf2zh_native'
                            router_used_val = engine_type_val == 'OpenAICompatible'
                            execution_metadata = {
                                "provider": engine_info.get("provider_type"),
                                "engine": engine_type_val,
                                "route": route_val,
                                "router_used": router_used_val,
                                "backend_git_sha": os.environ.get("GIT_SHA", "unknown"),
                                "attempt_epoch": last_attempt_epoch,
                                "attempt_number": engine_idx + 1,
                            }

                            logger.info(
                                f"Engine info: provider={engine_info.get('provider_type')}, "
                                f"engine={engine_type_val}, route={route_val}"
                            )

                            try:
                                quota_event = (ROUTER_STATES[job_id]["quota_defer_event"]
                                               if router_used_val else None)
                                translation_stream = quota_interruptible_stream(
                                    do_translate_async_stream(settings, input_path), quota_event
                                )
                                if not router_used_val:
                                    # The native free engine retries 429/5xx internally
                                    # without a router quota signal. Do not let it consume
                                    # the worker for an hour without making progress.
                                    def native_seconds(name, default):
                                        try:
                                            value = float(os.environ.get(name, default))
                                        except (ValueError, TypeError):
                                            return default
                                        return value if math.isfinite(value) and 1 <= value <= 3600 else default

                                    translation_stream = bounded_native_progress_stream(
                                        translation_stream,
                                        idle_timeout_seconds=native_seconds(
                                            "PDFTR_NATIVE_IDLE_SECONDS", 240.0
                                        ),
                                        max_total_seconds=native_seconds(
                                            "PDFTR_NATIVE_MAX_SECONDS", 1200.0
                                        ),
                                        abort=terminate_current_native_children,
                                    )
                                async with aclosing(translation_stream) as events:
                                    async for event in events:
                                        if job_id in CANCEL_REQUESTED:
                                            raise RuntimeError("Job cancellation requested during translation")
                                        stream_started = True
                                        ev_type = event.get("type")

                                        state = ROUTER_STATES.get(job_id, {})
                                        active_display_name = state.get("active_provider_name", display_name)
                                        log_msg = str(event)
                                        if not log_tail or log_tail[-1] != log_msg:
                                            log_tail.append(log_msg)

                                        with open(log_path, 'a', encoding='utf-8') as f:
                                            f.write(log_msg + "\n")

                                        if ev_type in ("progress_start", "progress_update", "progress_end", "finish"):
                                            new_percent = normalize_progress(event.get("overall_progress", event.get("percent")))
                                            percent = min(99.0, last_progress_percent if new_percent is None else max(last_progress_percent, new_percent))
                                            phase = event.get("phase", "processing")
                                            if phase == "completed":
                                                phase = "finalizing"

                                            if ev_type == "finish":
                                                finish_received = True
                                                current_state = ROUTER_STATES.get(job_id, {})
                                                if (quota_wait_for_state(current_state, router_used=router_used_val) is not None
                                                        or gemini_failed_segment_count(current_state, router_used=router_used_val) > 0):
                                                    # pdf2zh-next can report finish even when
                                                    # earlier segment translations silently failed.
                                                    percent = min(99.0, last_progress_percent)
                                                    phase = "processing"
                                                else:
                                                    percent = 99.0
                                                    phase = "finalizing"

                                            now_t = asyncio.get_event_loop().time()
                                            if ev_type == "finish" or now_t - last_progress_time > 0.5 or percent > last_progress_percent:
                                                last_progress_time = now_t
                                                last_progress_percent = percent
                                                await report_progress(
                                                    percent,
                                                    phase,
                                                    event.get("message", ""),
                                                    active_provider_name=active_display_name,
                                                    execution_metadata=execution_metadata,
                                                )

                                state = ROUTER_STATES.get(job_id, {})
                                if quota_wait_for_state(state, router_used=router_used_val) is not None:
                                    raise RuntimeError("Gemini Free quota wait required")
                                if job_id in CANCEL_REQUESTED:
                                    raise RuntimeError("Job cancellation requested after translation")
                                if not finish_received:
                                    raise RuntimeError("Translation engine ended without a finish event")
                                if gemini_failed_segment_count(state, router_used=router_used_val) > 0:
                                    # pdf2zh-next may still emit finish and write partial PDFs
                                    # after some individual Gemini requests returned 4xx/5xx.
                                    # An unrelated later success is not evidence those
                                    # untranslated units were recovered.
                                    raise RuntimeError(
                                        "Gemini translation requests failed; refusing incomplete PDF"
                                    )
                                if router_used_val and state.get("consecutive_router_failures", 0) >= 3:
                                    raise RuntimeError("Router exhausted providers repeatedly during translation")

                                # A finish event is not sufficient to publish a
                                # Japanese PDF: inspect the PDF and glossary first.
                                validate_translation_language(input_path, output_dir, lang_out)

                                job_success = True
                                await report_attempt(
                                    engine_info.get("id"),
                                    engine_idx + 1,
                                    state.get("active_provider_name", display_name),
                                    engine_info.get("model"),
                                    "completed",
                                )

                            except Exception as e:
                                import traceback
                                state = ROUTER_STATES.get(job_id, {})
                                active_display_name = state.get("active_provider_name", display_name)
                                pause_seconds = quota_wait_for_state(state, router_used=router_used_val)
                                if pause_seconds is not None:
                                    quota_wait_seconds = pause_seconds
                                    quota_defer_reason = (
                                        "provider_unavailable" if state.get("quota_defer_reason") == "provider_unavailable"
                                        else "quota_exhausted"
                                    )
                                    upstream_outage = quota_defer_reason == "provider_unavailable"
                                    final_error_str = (
                                        "Gemini HTTP 503: provider temporarily unavailable; retry deferred"
                                        if upstream_outage else "Waiting for Gemini Free quota to reset"
                                    )
                                    logger.info(
                                        "Job %s waiting for Gemini %s: %d seconds",
                                        job_id, quota_defer_reason, pause_seconds
                                    )
                                    await report_progress(
                                        last_progress_percent,
                                        "waiting_provider" if upstream_outage else "waiting_quota",
                                        "Gemini temporarily unavailable; retry scheduled"
                                        if upstream_outage else "Waiting for free API capacity; this job will be retried",
                                        active_provider_name=active_display_name,
                                        execution_metadata=execution_metadata,
                                    )
                                    if engine_info.get("id"):
                                        await report_attempt(
                                            engine_info.get("id"),
                                            engine_idx + 1,
                                            active_display_name,
                                            engine_info.get("model"),
                                            "failed",
                                            http_status=503 if upstream_outage else 429,
                                            error_message=final_error_str,
                                        )
                                    # A capacity wait is not grounds to run another translation provider.
                                    break
                                logger.exception(f"Job {job_id} failed with provider {active_display_name}")

                                error_str = str(e)
                                http_status_code = None
                                http_err = extract_http_status_error(e)
                                if http_err:
                                    http_status_code = getattr(http_err.response, "status_code", getattr(http_err.response, "status", None))
                                    body = getattr(http_err.response, "text", getattr(http_err.response, "content", b""))
                                    if isinstance(body, bytes):
                                        body = body.decode('utf-8', errors='replace')
                                    body = str(body)[:2048]
                                    req_url = str(getattr(http_err.request, "url", ""))

                                    if http_status_code in (301, 302, 307, 308):
                                        error_str = f"HTTP {http_status_code} Base URL redirects. Please use the final API URL."
                                    elif http_status_code == 401:
                                        error_str = f"HTTP {http_status_code} API key is invalid."
                                    elif http_status_code == 429:
                                        error_str = f"HTTP {http_status_code} Rate limit or quota exceeded."
                                    elif http_status_code == 400:
                                        error_str = f"HTTP {http_status_code} Model/Base URL/request parameter may be invalid."
                                    elif http_status_code and http_status_code >= 500:
                                        error_str = f"HTTP {http_status_code} Provider server error."
                                    else:
                                        error_str = f"HTTP {http_status_code} API request failed."

                                    log_tail.append("--- HTTPStatusError Detail ---")
                                    log_tail.append(f"Provider: {active_display_name}")
                                    log_tail.append(f"Request URL: {req_url}")
                                    log_tail.append(f"Status Code: {http_status_code}")
                                    log_tail.append(f"Stream Started: {stream_started}")
                                    if http_status_code in (301, 302, 307, 308):
                                        log_tail.append("Response Body: <HTML response omitted due to redirect>")
                                    elif "<html" in body.lower() or "<!doctype html>" in body.lower():
                                        log_tail.append("Response Body: <HTML response omitted>")
                                    else:
                                        log_tail.append(f"Response Body:\n{body}")
                                    log_tail.append("------------------------------")
                                elif isinstance(e, (httpx.TimeoutException, httpx.ConnectError)):
                                    error_str = "LLM API request failed: Connection error or timeout."

                                log_tail.append(f"Exception:\n{traceback.format_exc()}")
                                final_error_str = error_str

                                try:
                                    await report_progress(
                                        last_progress_percent,
                                        "failed",
                                        error_str,
                                        active_provider_name=active_display_name,
                                        log_tail=list(log_tail)[-200:],
                                        execution_metadata=execution_metadata,
                                    )
                                except Exception:
                                    logger.exception("failed to report failed progress")

                                if engine_info.get("id"):
                                    await report_attempt(
                                        engine_info.get("id"),
                                        engine_idx + 1,
                                        active_display_name,
                                        engine_info.get("model"),
                                        "failed",
                                        http_status=http_status_code,
                                        error_message=error_str,
                                    )

                                # Rebuild the PDF once through the same job-specific
                                # Gemini cache. Successful translations are cached,
                                # so only missing text should need new API requests.
                                # Never accept an incomplete first-pass PDF.
                                unresolved = gemini_failed_segment_count(
                                    state, router_used=router_used_val
                                )
                                recovery_pass = engine_info.get("recovery_pass", 0)
                                if (
                                    router_used_val
                                    and pause_seconds is None
                                    and job_id not in CANCEL_REQUESTED
                                    and should_recover_router_attempt(
                                        unresolved_count=unresolved,
                                        recovery_pass=recovery_pass,
                                    )
                                ):
                                    engines_to_try.insert(
                                        engine_idx + 1,
                                        {**engine_info, "recovery_pass": recovery_pass + 1},
                                    )
                                    logger.warning(
                                        "Job %s: %d unresolved Gemini requests; "
                                        "retrying same route with cached paragraphs (pass %d)",
                                        job_id, unresolved, recovery_pass + 1,
                                    )

                        state = ROUTER_STATES.pop(job_id, None)
                        final_display_name = state.get("active_provider_name", "Unknown") if state else "Unknown"
                        if state and state.get("stats"):
                            stats_list = list(state["stats"].values())
                            if stats_list:
                                try:
                                    response = await client.post(
                                        f"{worker_api}/agent/jobs/{job_id}/provider_stats",
                                        json={"stats": stats_list},
                                        headers={"Authorization": f"Bearer {agent_token}"}
                                    )
                                    response.raise_for_status()
                                except Exception as e:
                                    logger.warning(f"Failed to flush stats: {e}")

                        quota_deferred = False
                        archived_rows = 0
                        if quota_wait_seconds is not None:
                            if native_writer_active():
                                # A failed shutdown must not claim a durable checkpoint
                                # or scrub the cache while a native writer survives.
                                raise RuntimeError("Native writer still active; refusing quota deferral")
                            if cache_secret and cache_expiry is not None:
                                try:
                                    archived_rows = archive_job_cache(
                                        job_id, cache_expiry, cache_secret,
                                        ENGINE_CACHE_DB, JOB_CACHE_ARCHIVE_DIR,
                                    )
                                    if archived_rows:
                                        logger.info("Sealed %d cached segments for deferred job %s",
                                                    archived_rows, job_id)
                                except Exception as exc:
                                    logger.warning("Job %s encrypted cache archive skipped: %s",
                                                   job_id, type(exc).__name__)
                            try:
                                await request_quota_deferral(
                                    client, worker_api, agent_token, job_id, quota_wait_seconds,
                                    worker_id=worker_id, claimed_at=job.get("claimed_at", ""),
                                    reason=quota_defer_reason,
                                )
                                quota_deferred = True
                                logger.info("Job %s durably deferred for %d seconds", job_id, quota_wait_seconds)
                            except Exception as e:
                                logger.error("Failed to durably defer job %s: %s", job_id, e)

                        if job_success:
                            try:
                                payload = {}
                                if "execution_metadata" in locals() and execution_metadata:
                                    payload["execution_metadata"] = execution_metadata
                                response = await client.post(
                                    f"{worker_api}/agent/jobs/{job_id}/succeeded",
                                    json=payload,
                                    headers={"Authorization": f"Bearer {agent_token}"}
                                )
                                response.raise_for_status()
                            except Exception as e:
                                logger.error(f"failed to report success: {e}")
                        elif not quota_deferred:
                            try:
                                payload = {"error_message": str(final_error_str)[:500]}
                                if "execution_metadata" in locals() and execution_metadata:
                                    payload["execution_metadata"] = execution_metadata
                                response = await client.post(
                                    f"{worker_api}/agent/jobs/{job_id}/failed",
                                    json=payload,
                                    headers={"Authorization": f"Bearer {agent_token}"}
                                )
                                response.raise_for_status()
                            except Exception as e:
                                logger.error(f"failed to report failure: {e}")

                        # Canceled jobs must not leave an encrypted checkpoint
                        # that an unrelated future claim could resurrect.
                        if job_id in CANCEL_REQUESTED:
                            quota_deferred = False
                        # Only discard plaintext after a durable encrypted
                        # archive exists; a deferred job without one can still
                        # benefit from its ephemeral same-container cache.
                        if not quota_deferred or archived_rows:
                            try:
                                purged = purge_job_cache(
                                    job_id, ENGINE_CACHE_DB, JOB_CACHE_ARCHIVE_DIR,
                                    delete_archive=not quota_deferred,
                                )
                                if purged:
                                    logger.info("Scrubbed %d cached plaintext segments for job %s",
                                                purged, job_id)
                            except Exception as exc:
                                logger.error("Cache scrub failed for job %s: %s",
                                             job_id, type(exc).__name__)
                    except AlreadyTranslatedPDFError as e:
                        logger.info("Job %s rejected: already translated PDF input", job_id)
                        log_tail.append(str(e))
                        await report_progress(
                            percent=0,
                            phase="failed",
                            message=str(e),
                            status="failed",
                            error_msg=str(e),
                            log_tail=list(log_tail),
                        )
                    except Exception as e:
                        import traceback
                        logger.error(f"Agent loop job error: {e}")
                        tb_str = traceback.format_exc()
                        log_tail.append(tb_str)
                        await report_progress(
                            percent=100,
                            phase="failed",
                            message="Conversion failed",
                            status="failed",
                            error_msg=str(e)
                        )
                except Exception as e:
                    logger.error(f"Agent loop error: {e}")
                    break
                finally:
                    if current_claim_id is not None:
                        ACTIVE_JOB_IDS.discard(current_claim_id)
                        try:
                            if current_claim_id in CANCEL_REQUESTED:
                                # A remote DELETE may have disconnected or timed
                                # out after setting the cancellation flag.
                                # Purge local private files without relying on
                                # the caller reconnecting; D1 remains tombstoned.
                                response = await delete_job(current_claim_id)
                                if response.status_code != 200:
                                    logger.error("Cancelled job %s local cleanup incomplete", current_claim_id)
                        except Exception:
                            logger.exception("Cancelled job local cleanup failed: %s", current_claim_id)
                        finally:
                            finished = ACTIVE_JOB_DONE.pop(current_claim_id, None)
                            if finished is not None:
                                finished.set()
            try:
                await asyncio.wait_for(WAKE_EVENT.wait(), timeout=60.0)
            except asyncio.TimeoutError:
                pass

# Keep the advisory lock until process exit, including shutdown: a native
# translation thread may still be alive after asynchronous shutdown starts.
PC_WRITER_LOCK_FD: int | None = None

def acquire_pc_writer_lock(data_dir: str) -> int:
    path = os.path.join(data_dir, ".pc-api-writer.lock")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        os.close(fd)
        raise RuntimeError("Another PC API writer owns this storage; refusing multi-process startup") from exc
    return fd

@app.on_event("startup")
async def startup_event():
    global PC_WRITER_LOCK_FD
    if PC_WRITER_LOCK_FD is None:
        PC_WRITER_LOCK_FD = acquire_pc_writer_lock(DATA_DIR)
    if os.environ.get("PC_AGENT_AUTOSTART") != "false":
        asyncio.create_task(agent_loop())
