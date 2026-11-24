"""Isolated real pdf2zh-next PDF pipeline with a localhost-only fake OpenAI API.

The input MUST be a PDFTR synthetic fixture created by
scripts/generate_pdftr_synthetic_paper.py. It never calls a live API.
"""
import asyncio
import argparse
import http.server
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

ROOT=Path(os.environ.get('PDFTR_MOCK_TEST_ROOT','/tmp/pdftr-synthetic-e2e'))
VENV=os.environ.get('PDFTR_MOCK_TEST_PYTHON', sys.executable)
PDF=Path(os.environ.get('PDFTR_MOCK_TEST_PDF', '/tmp/pdftr-synthetic-2page-20261124.pdf'))
ARCHIVE_TEST=os.environ.get('PDFTR_MOCK_ENCRYPTED_CACHE')=='1'
JOB_ID='synthetic-encrypted-cache-e2e'
JOB_MODEL='route-'+hashlib.sha256(JOB_ID.encode()).hexdigest()[:14]


SYNTHETIC_TITLE = "Synthetic Magnetic Resonance WPT Translation Validation"
SYNTHETIC_AUTHOR = "PDFTR deterministic QA fixture"


def verify_synthetic_paper(path: Path) -> None:
    """Refuse to process user or other real PDFs in a probe that logs prompts."""
    if not path.is_file() or path.suffix.lower() != ".pdf":
        raise ValueError("Only a generated PDFTR synthetic PDF may be used")
    metadata = subprocess.run(
        ["pdfinfo", str(path)], check=True, capture_output=True, text=True,
        timeout=15,
    ).stdout
    fields = dict(
        line.split(":", 1) for line in metadata.splitlines() if ":" in line
    )
    if (fields.get("Title", "").strip() != SYNTHETIC_TITLE
        or fields.get("Author", "").strip() != SYNTHETIC_AUTHOR):
        raise ValueError("Non-synthetic PDF rejected from localhost mock test")



class Handler(http.server.BaseHTTPRequestHandler):
    count=0
    samples=[]
    lock=threading.Lock()
    current_run=0
    fail_first_after=int(os.environ.get('PDFTR_MOCK_FAIL_FIRST_AFTER','0'))
    def log_message(self,*args): pass
    def do_POST(self):
        if self.path!='/v1/chat/completions':
            self.send_error(404);return
        try:
            size=int(self.headers.get('content-length','0'))
            obj=json.loads(self.rfile.read(size))
        except Exception:
            self.send_error(400);return
        with Handler.lock:
            Handler.count+=1
            n=Handler.count
        try:
            prompt=obj.get('messages',[{}])[-1].get('content','')
            if not isinstance(prompt,str):prompt=str(prompt)
            input_text=prompt.rsplit('Input:\n\n',1)[-1]
            if len(Handler.samples)<6:
                with Handler.lock:Handler.samples.append({'n':n,'model':obj.get('model'),'input_length':len(input_text),'start':input_text[:160]})
            translated=input_text.replace('magnetic resonance wireless power transfer','磁界共鳴による無線電力伝送').replace('This document is synthetic','これは合成文書です').replace('Table 1.','表1.').replace('measured coupling coefficient','模擬結合係数')
            if translated==input_text:
                translated='技術文書の翻訳テスト: '+input_text
            out={'id':f'chatcmpl-synthetic-{n}','object':'chat.completion','created':1764000000,
                 'model':obj.get('model','synthetic'),
                 'choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':translated}}],
                 'usage':{'prompt_tokens':len(prompt)//4+1,'completion_tokens':len(translated)//4+1,'total_tokens':(len(prompt)+len(translated))//4+2}}
            if Handler.current_run==1 and Handler.fail_first_after and n>Handler.fail_first_after:
                self.send_response(400);self.end_headers();self.wfile.write(b'intentional synthetic interruption');return
            if n>1000:
                self.send_response(400);self.end_headers();self.wfile.write(b'exceeded synthetic test cap');return
            raw=json.dumps(out,ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(raw)))
            self.end_headers();self.wfile.write(raw)
        except Exception as e:
            print('MOCK_ERROR',type(e).__name__,str(e)[:100],flush=True)
            self.send_error(500)


async def worker(url,folder):
    from pdf2zh_next.high_level import SettingsModel,do_translate_async_stream
    output=Path(folder);output.mkdir(parents=True,exist_ok=True)
    if ARCHIVE_TEST and os.environ.get('PDFTR_MOCK_RUN_NUMBER')=='2':
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pc-api-python'))
        from job_cache_archive import restore_job_cache
        restored=restore_job_cache(JOB_ID,int(time.time()),os.environ['PDFTR_MOCK_ENCRYPTION_KEY'],
                      Path.home()/'.cache/pdf2zh_next/cache.v1.db',ROOT/'encrypted-archives')
        print('ARCHIVE_RESTORED_ROWS',restored,flush=True)
    settings=SettingsModel(
      translation={'lang_in':'en','lang_out':'ja','output':str(output),'qps':4,'pool_max_workers':4,'no_auto_extract_glossary':True},
      pdf={'watermark_output_mode':'no_watermark','skip_scanned_detection':True,'translate_table_text':False},
      translate_engine_settings={'translate_engine_type':'OpenAICompatible','openai_compatible_model':JOB_MODEL if ARCHIVE_TEST else 'synthetic-e2e-model','openai_compatible_base_url':url+'/v1','openai_compatible_api_key':'local-synthetic-only','openai_compatible_timeout':'30'}
    )
    eventcounts={}
    try:
        async for ev in do_translate_async_stream(settings,PDF):
            ty=ev.get('type') if isinstance(ev,dict) else type(ev).__name__
            eventcounts[ty]=eventcounts.get(ty,0)+1
            if ty in ('finish','error'):
                print('WORKER_EVENT',ty,str(ev)[:900],flush=True)
        print('WORKER_EVENTS',json.dumps(eventcounts),flush=True)
    except Exception as e:
        print('WORKER_ERROR',type(e).__name__,str(e)[:500],flush=True)
        raise
    pdfs=[str(p) for p in output.rglob('*.pdf')]
    print('WORKER_OUTPUTS',json.dumps(pdfs),flush=True)
    if not pdfs:raise RuntimeError('No translated PDF created')


def main():
    arg=argparse.ArgumentParser();arg.add_argument('--worker',action='store_true');arg.add_argument('--url');arg.add_argument('--out');a=arg.parse_args()
    verify_synthetic_paper(PDF)
    if a.worker:
        asyncio.run(worker(a.url,a.out));return
    ROOT.mkdir(parents=True,exist_ok=True)
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    url=f'http://127.0.0.1:{server.server_address[1]}'
    print('START MOCK ONLY',url,flush=True)
    summary=[]
    archive_key=os.urandom(32).hex() if ARCHIVE_TEST else ''
    try:
        for i in range(1, int(os.environ.get('PDFTR_MOCK_TEST_RUNS','2')) + 1):
            Handler.current_run=i
            out=ROOT/f'run{i}'
            home=ROOT/(f'isolated-home-{i}' if ARCHIVE_TEST else 'isolated-home')
            if ARCHIVE_TEST and i>1:
                # Public BabelDOC layout models/fonts can be shared; the
                # sensitive per-job translator SQLite cache cannot.
                previous=ROOT/'isolated-home-1'/'.cache/babeldoc'
                shared=home/'.cache/babeldoc'
                shared.mkdir(parents=True,exist_ok=True)
                for folder in ('models','fonts'):
                    original=previous/folder
                    if original.exists() and not (shared/folder).exists():
                        (shared/folder).symlink_to(original, target_is_directory=True)
            env=os.environ.copy();env['HOME']=str(home);env['PYTHONUNBUFFERED']='1';env['OMP_NUM_THREADS']='1'
            env['PDFTR_MOCK_RUN_NUMBER']=str(i)
            if ARCHIVE_TEST:env['PDFTR_MOCK_ENCRYPTION_KEY']=archive_key
            env['OPENBLAS_NUM_THREADS']='1';env['NO_PROXY']='127.0.0.1,localhost'
            before=Handler.count;start=time.monotonic()
            print('RUN_START',i,'api_before',before,flush=True)
            try:
                with (ROOT/f'run{i}.log').open('w') as log:
                    result=subprocess.run([VENV,__file__,'--worker','--url',url,'--out',str(out)],env=env,stdout=log,stderr=subprocess.STDOUT,timeout=600)
                rc=result.returncode
            except subprocess.TimeoutExpired:
                rc=124
            count=Handler.count-before
            elapsed=round(time.monotonic()-start,2)
            pdfs=[str(p) for p in out.rglob('*.pdf')] if out.exists() else []
            summary.append({'run':i,'rc':rc,'api_calls':count,'elapsed_seconds':elapsed,'pdf_outputs':pdfs})
            print('RUN_DONE',json.dumps(summary[-1]),flush=True)
            if ARCHIVE_TEST and i==1 and rc==0 and pdfs:
                sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pc-api-python'))
                from job_cache_archive import archive_job_cache,purge_job_cache
                cache_db=home/'.cache/pdf2zh_next/cache.v1.db'
                stored=archive_job_cache(JOB_ID,int(time.time())+3600,archive_key,
                                         cache_db,ROOT/'encrypted-archives')
                wiped=purge_job_cache(JOB_ID,cache_db,ROOT/'encrypted-archives',delete_archive=False)
                print('ARCHIVE_SAVED_ROWS',stored,'PLAINTEXT_PURGED_ROWS',wiped,flush=True)
                if stored<1 or wiped!=stored:raise RuntimeError('Encrypted cache export or purge failed')
            if rc!=0 or not pdfs:
                print('RUN_LOG_TAIL',i,flush=True)
                with (ROOT/f'run{i}.log').open() as log:
                    print(''.join(log.readlines()[-45:])[-9500:],flush=True)
                if i==1 and Handler.fail_first_after and rc!=0:
                    print('FIRST_RUN_EXPECTED_FAILURE',i,'calls',count,flush=True)
                    continue
                break
        print('MOCK_SAMPLES',json.dumps(Handler.samples,ensure_ascii=False),flush=True)
        print('SUMMARY',json.dumps(summary),flush=True)
        (ROOT/'summary.json').write_text(json.dumps({'runs':summary,'samples':Handler.samples},ensure_ascii=False,indent=2))
    finally:
        server.shutdown();server.server_close()


if __name__=='__main__':main()
