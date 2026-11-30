"""Invoke the *actual* PDFTR native BabelDOC driver against a synthetic loopback SIWC response.
Use only in an isolated Docker container: no credentials, real models or ChatGPT quota.
"""
import asyncio
import os
from pathlib import Path
import sys
sys.path.insert(0, '/feature/companion/scripts')
from local_pdf_driver import translate_file
ROOT = Path('/work')
source = ROOT / 'source-page-2.pdf'
target = ROOT / os.environ.get('PDFTR_TEST_OUTPUT', 'companion-mock-output')
if not source.is_file() or target.exists():
    raise RuntimeError('Need fresh input + output path')
asyncio.run(translate_file(source,target, 'http://127.0.0.1:'+os.environ.get('PDFTR_TEST_PORT','18794')+'/v1',
    os.environ.get('PDFTR_TEST_SECRET','test-local-siwc-bridge-no-auth-20261130')))
assert list(target.rglob('*.pdf'))
print('ACTUAL_NATIVE_PDFTR_COMPANION_TRANSLATION_SUCCESS')
