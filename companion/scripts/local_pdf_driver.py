#!/usr/bin/env python3
"""Local, user-owned PDFTR/BabelDOC path to an authenticated loopback Companion.

No cloud Worker, remote PC API, shared OAuth tokens, or automatic AI retries here.
This script intentionally does not import pdf2zh-next until actual translation.
"""
import argparse
import asyncio
from contextlib import aclosing
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
from urllib.parse import urlparse


def local_endpoint(value: str) -> str:
    parsed = urlparse(value)
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("A valid numeric loopback port is required.") from None
    if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or
            not isinstance(port, int) or port < 1 or port > 65535 or
            parsed.netloc != f"127.0.0.1:{port}" or parsed.path != "/v1" or
            parsed.params or parsed.query or parsed.fragment):
        raise ValueError("Only http://127.0.0.1:<port>/v1 is supported.")
    return value


def load_local_proxy_key(file: Path) -> str:
    file = Path(file)
    details = file.lstat()
    if (not stat.S_ISREG(details.st_mode) or details.st_nlink != 1 or
            details.st_uid != os.getuid() or details.st_mode & 0o077):
        raise PermissionError("Local proxy key must be a regular owner-only file (0600).")
    secret = file.read_text(encoding="utf-8").strip()
    if len(secret) < 16 or "\n" in secret or "\r" in secret:
        raise ValueError("Invalid local proxy key content.")
    return secret


def make_settings(settings_cls, output_dir: str, base_url: str, proxy_key: str, workers: int = 1):
    if workers != 1:
        raise ValueError("Only one worker is allowed until quota behavior is measured.")
    local_endpoint(base_url)
    if not isinstance(proxy_key, str) or not proxy_key.strip():
        raise ValueError("Proxy key is required.")
    return settings_cls(
        basic={"debug": False},
        translation={
            "lang_in": "en", "lang_out": "ja", "output": output_dir,
            "pool_max_workers": 1,
            "term_pool_max_workers": 1,
            "no_auto_extract_glossary": True,
            # Prevent a prior ChatGPT profile's ambiguous engine-cache entries
            # from crossing account boundaries. The Companion caches per profile.
            "ignore_cache": True,
        },
        pdf={"watermark_output_mode": "no_watermark"},
        translate_engine_settings={
            "translate_engine_type": "OpenAICompatible",
            "openai_compatible_model": "pdftr-siwc",
            "openai_compatible_base_url": base_url,
            "openai_compatible_api_key": proxy_key,
        },
    )


def read_bridge_status(endpoint: str, proxy_key: str) -> dict:
    """Fetch sanitized loopback-only counters without honoring proxy environment."""
    import httpx
    local_endpoint(endpoint)
    try:
        with httpx.Client(timeout=5.0, trust_env=False, follow_redirects=False) as client:
            response = client.get(endpoint + "/pdftr/status",
                                  headers={"Authorization": "Bearer " + proxy_key})
            if response.status_code != 200:
                raise RuntimeError("The local Companion status endpoint refused the request.")
            data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Malformed Companion status")
        return data
    except (httpx.HTTPError, ValueError) as exc:
        raise RuntimeError("Could not verify the local Companion status.") from exc


def validate_bridge_result(before: dict, after: dict) -> int:
    """Reject native PDFs if ANY translation segment failed or server restarted."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise RuntimeError("Invalid Companion counter status.")
    fields = ("successfulResponses", "rejectedResponses", "requestsMade")
    for record in (before, after):
        if any(type(record.get(key)) is not int or record[key] < 0 for key in fields):
            raise RuntimeError("Invalid Companion counter status.")
        if not isinstance(record.get("instanceId"), str) or not record["instanceId"]:
            raise RuntimeError("Invalid Companion instance status.")
        if record.get("modelAlias") != "pdftr-siwc":
            raise RuntimeError("Invalid Companion model status.")
    if before["instanceId"] != after["instanceId"]:
        raise RuntimeError("Companion instance restarted during PDF translation.")
    if any(after[key] < before[key] for key in fields):
        raise RuntimeError("Invalid Companion counter reset during translation.")
    if after["rejectedResponses"] != before["rejectedResponses"]:
        raise RuntimeError("Companion rejected an AI translation segment; PDF incomplete.")
    successes = after["successfulResponses"] - before["successfulResponses"]
    if successes < 1:
        raise RuntimeError("PDF translation had no successful Companion inference responses.")
    return successes


async def translate_file(source: Path, target: Path, endpoint: str, proxy_key: str) -> None:
    project_api = Path(__file__).resolve().parents[2] / "pc-api-python"
    sys.path.insert(0, str(project_api))
    from pdf2zh_next.high_level import SettingsModel
    from native_translation_lifecycle import managed_translation_stream
    from translated_pdf_input import reject_previously_translated_pdf
    from translation_language_quality import validate_translation_language

    reject_previously_translated_pdf(str(source), str(target) + ".preflight.log")
    bridge_before = read_bridge_status(endpoint, proxy_key)
    if target.exists():
        raise FileExistsError("Output directory already exists; choose a fresh destination.")
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".pdftr-siwc-staging-", dir=target.parent))
    try:
        settings = make_settings(SettingsModel, str(stage), endpoint, proxy_key)
        settings.validate_settings()
        events_seen = 0
        async with aclosing(managed_translation_stream(settings, source)) as events:
            async for _event in events:
                # Avoid logging text, prompt fragments, account identity or secrets.
                events_seen += 1
        validate_translation_language(str(source), str(stage), "ja")
        bridge_after = read_bridge_status(endpoint, proxy_key)
        valid_segments = validate_bridge_result(bridge_before, bridge_after)
        if not list(stage.rglob("*.pdf")):
            raise RuntimeError("Translation produced no PDF output.")
        stage.rename(target)
        print("PDFTR local translation published after Japanese PDF/glossary validation.")
        print("Output directory:", target)
        print("Engine progress events:", events_seen)
        print("Verified successful Companion translation responses:", valid_segments)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, help="Original, un-translated English PDF")
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    parser.add_argument("--endpoint", required=True, help="http://127.0.0.1:<port>/v1")
    parser.add_argument("--api-key-file", type=Path, required=True, help="Companion secret file mode 0600")
    parser.add_argument("--check", action="store_true", help="Check arguments only; use no inference")
    opts = parser.parse_args(argv)
    if not opts.pdf.is_file() or opts.pdf.suffix.lower() != ".pdf":
        parser.error("A local source PDF is required.")
    if opts.output.exists():
        parser.error("Output directory must not exist; files are never overwritten.")
    try:
        endpoint = local_endpoint(opts.endpoint)
        key = load_local_proxy_key(opts.api_key_file)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    if opts.check:
        print("Local PDFTR Companion input and credential-file preflight accepted; no inference.")
        return
    try:
        asyncio.run(translate_file(opts.pdf.resolve(), opts.output.resolve(), endpoint, key))
    except Exception as exc:
        # Errors from upstream SDK/translators can contain user text or API data.
        print("PDFTR local translation failed (" + type(exc).__name__ + "); no output published.",
              file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
