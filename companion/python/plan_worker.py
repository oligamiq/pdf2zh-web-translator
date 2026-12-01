#!/usr/bin/env python3
"""Local PDFTR companion actions via independently published MIT SIWC library.

The process speaks a single bounded JSON request/response over stdin/stdout to
its *own* Node parent. Credentials never leave the Linux Secret Service.
No ChatGPT browser cookies, backend-api calls or official DevKit code.
"""
from __future__ import annotations
import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
import sys
from urllib.parse import parse_qs, urlsplit

# Python -I blocks import injection: explicitly trust only this worker's own source directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from plan_security import HostIdentifierStore, verify_openai_id_token_jwks, PlanSecurityError
from plan_store import KeyringCredentials, PlanStoreError

JWKS_URL = 'https://auth.openai.com/.well-known/jwks.json'
RESPONSES_URL = 'https://api.openai.com/v1/responses'
MAX_OUTPUT_CHARS = 64000


class PlanWorkerError(RuntimeError):
    def __init__(self, code='siwc_error'):
        self.code = code if isinstance(code,str) and re.fullmatch('[a-z0-9_]{1,70}',code) else 'siwc_error'
        super().__init__(self.code)


def parse_authorization_callback(path: str, *, expected_state: str,
                                  registration: bool, existing_client_id: str | None) -> dict:
    url = urlsplit(path)
    if url.path != '/auth/callback' or url.netloc or url.fragment:
        raise PlanWorkerError('callback_path_invalid')
    params = parse_qs(url.query, keep_blank_values=True, strict_parsing=True)
    if any(len(values) != 1 for values in params.values()):
        raise PlanWorkerError('callback_duplicate_parameters')
    if not secrets.compare_digest(params.get('state',[''])[0], expected_state):
        raise PlanWorkerError('callback_state_invalid')
    if 'error' in params:
        raise PlanWorkerError('sign_in_declined')
    code = params.get('code',[''])[0]
    if not code or len(code) > 4096:
        raise PlanWorkerError('callback_code_invalid')
    candidate = params.get('client_id',[''])[0]
    if registration:
        if not re.fullmatch(r'oaiapp_[A-Za-z0-9_-]{3,160}',candidate):
            raise PlanWorkerError('issued_client_id_missing')
        client_id = candidate
    else:
        if not existing_client_id or (candidate and candidate != existing_client_id):
            raise PlanWorkerError('registered_client_changed')
        client_id = existing_client_id
    return {'client_id':client_id,'code':code,'state':expected_state}


def validate_request_body(payload: dict) -> dict:
    """Do not silently remove unsupported tools or paid-inference parameters."""
    if not isinstance(payload,dict) or set(payload)-{'model','input','instructions'}:
        raise PlanWorkerError('unsupported_inference_parameters')
    model = payload.get('model')
    if not isinstance(model,str) or not re.fullmatch(r'[a-zA-Z0-9._-]{1,150}',model):
        raise PlanWorkerError('invalid_model')
    messages = payload.get('input')
    if not isinstance(messages,list) or not 1 <= len(messages) <= 64:
        raise PlanWorkerError('invalid_input')
    instructions = payload.get('instructions','')
    if not isinstance(instructions,str):
        raise PlanWorkerError('invalid_instructions')
    clean=[]
    for msg in messages:
        if not isinstance(msg,dict) or set(msg) != {'role','content'}:
            raise PlanWorkerError('unsupported_message')
        role, text = msg['role'], msg['content']
        if role not in ('user','assistant','developer','system') or not isinstance(text,str):
            raise PlanWorkerError('unsupported_message')
        if role in ('system','developer'):
            instructions = (instructions+'\n\n'+text).strip()
        else:
            clean.append({'role':role,'content':text})
    if not any(m['role']=='user' for m in clean) or sum(len(m['content']) for m in clean)+len(instructions)>16000:
        raise PlanWorkerError('input_too_large_or_missing_user')
    return {'model':model,'input':clean,'instructions':instructions,'store':False,'stream':True}


async def consume_response_stream(lines, max_chars=MAX_OUTPUT_CHARS) -> str:
    output=[]
    chars=0
    completed=False
    async for line in lines:
        if not isinstance(line,str) or not line.startswith('data: '):
            continue
        data=line[6:].strip()
        if data=='[DONE]':
            continue
        try:
            event=json.loads(data)
        except ValueError as exc:
            raise PlanWorkerError('malformed_inference_stream') from exc
        if not isinstance(event,dict):
            raise PlanWorkerError('malformed_inference_event')
        event_type=event.get('type')
        if event_type=='response.output_text.delta':
            delta=event.get('delta')
            if not isinstance(delta,str):
                raise PlanWorkerError('malformed_inference_delta')
            chars+=len(delta)
            if chars>max_chars:
                raise PlanWorkerError('response_limit_exceeded')
            output.append(delta)
        elif event_type=='response.completed':
            if event.get('response',{}).get('status') not in (None,'completed'):
                raise PlanWorkerError('inference_not_completed')
            completed=True
        elif event_type in ('response.failed','response.incomplete','error'):
            error=event.get('error') or event.get('response',{}).get('error') or {}
            code=error.get('code') if isinstance(error,dict) else None
            raise PlanWorkerError(code or 'inference_failed')
    text=''.join(output)
    if not completed or not text.strip():
        raise PlanWorkerError('inference_not_completed')
    return text


def _load_credentials(store):
    from chatgpt_plan_auth import ChatGPTCredentials
    data=store.load()
    if data is None:
        return None
    try:
        cred=ChatGPTCredentials.from_entry_data(data)
        if not cred.sub or not cred.client_id.startswith('oaiapp_') or not cred.ext_agent_host_id:
            raise ValueError('Malformed account registration')
        return cred
    except (KeyError, ValueError, TypeError) as exc:
        raise PlanWorkerError('invalid_stored_registration') from exc


def _status(store):
    from chatgpt_plan_auth import PLAN_SCOPE
    cred=_load_credentials(store)
    if cred is None:
        return {'status':'disconnected','sharing':False}
    return {'status':'connected','sharing':PLAN_SCOPE in cred.scopes,
            'profileId':cred.unique_id,'profileLabel':cred.email}


async def _fetch_verified_jwks(client):
    resp=await client.get(JWKS_URL,timeout=15)
    resp.raise_for_status()
    return resp.json()


def _save_rotated_credentials(store, original, updated):
    """Keep the previously JWKS-verified ID token; refresh has no fresh OIDC nonce."""
    if (updated.unique_id != original.unique_id or
        updated.ext_agent_host_id != original.ext_agent_host_id):
        raise PlanWorkerError('oauth_account_switched')
    # A refresh response can include another ID token, but our registration
    # had no fresh nonce to bind that new token. Do not persist it unverified.
    updated.id_token = original.id_token
    store.save(updated.as_entry_data())


async def _models(store, client):
    from chatgpt_plan_auth import ChatGPTAuth, PLAN_SCOPE, async_get_subscription_models
    cred=_load_credentials(store)
    if not cred:
        raise PlanWorkerError('sign_in_required')
    if PLAN_SCOPE not in cred.scopes:
        raise PlanWorkerError('sharing_not_enabled')
    auth=ChatGPTAuth(cred,client=client,on_update=lambda fresh:_save_rotated_credentials(store,cred,fresh))
    # Never fall back to hardcoded model suggestions if account catalog fails.
    catalog=await async_get_subscription_models(client,auth)
    return [{'slug':slug} for slug in catalog if isinstance(slug,str) and re.fullmatch('[a-zA-Z0-9._-]{1,150}',slug)]


async def _infer(store, client, payload):
    from chatgpt_plan_auth import ChatGPTAuth, PLAN_SCOPE, async_get_subscription_models
    cred=_load_credentials(store)
    if not cred:
        raise PlanWorkerError('sign_in_required')
    if PLAN_SCOPE not in cred.scopes:
        raise PlanWorkerError('sharing_not_enabled')
    body=validate_request_body(payload)
    auth=ChatGPTAuth(cred,client=client,on_update=lambda fresh:_save_rotated_credentials(store,cred,fresh))
    models=await async_get_subscription_models(client,auth)
    if body['model'] not in models:
        raise PlanWorkerError('model_not_available')
    token=await auth.async_get_access_token()
    # No SDK inference retry (even HTTP 429/5xx). No automatic duplicate credit spend.
    async with client.stream('POST',RESPONSES_URL,headers={
            'Authorization':'Bearer '+token,'Accept':'text/event-stream'},json=body,
            timeout=150) as res:
        if res.status_code != 200:
            code='upstream_response_error'
            try:
                raw=await res.aread()
                parsed=json.loads(raw[:8192])
                err=parsed.get('error',{})
                if isinstance(err,dict) and isinstance(err.get('code'),str):
                    code=err['code']
            except (ValueError,TypeError):
                pass
            raise PlanWorkerError(code)
        return {'text':await consume_response_stream(res.aiter_lines())}


def _read_callback(*, expected_state: str, expected_path='/auth/callback', port=1455, timeout=180):
    """Listen on IPv4 loopback and ignore requests without the current OAuth state."""
    result={'path':None}
    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            accepted=False
            if result['path'] is None:
                try:
                    url=urlsplit(self.path)
                    if url.path==expected_path and not url.netloc and not url.fragment:
                        params=parse_qs(url.query,keep_blank_values=True,strict_parsing=True)
                        if (all(len(v)==1 for v in params.values()) and
                            secrets.compare_digest(params.get('state',[''])[0],expected_state) and
                            ('code' in params or 'error' in params)):
                            result['path']=self.path
                            accepted=True
                except ValueError:
                    pass
            body=(b'OAuth callback received; return to the PDFTR Companion.' if accepted else
                  b'This request is not the active PDFTR OAuth callback.')
            self.send_response(200 if accepted else 404)
            self.send_header('Content-Type','text/plain; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *_):
            # OAuth callback URLs include authorization codes: never log paths.
            pass
    server=HTTPServer(('127.0.0.1',port),CallbackHandler)
    server.timeout=min(1,timeout)
    return server,result


def _wait_for_callback(server, result, *, timeout=180):
    """Never let favicon, speculative browser requests or wrong-state URLs consume OAuth."""
    deadline=time.monotonic()+timeout
    while result['path'] is None:
        remaining=deadline-time.monotonic()
        if remaining<=0:
            break
        server.timeout=min(0.5,remaining)
        server.handle_request()
    return result['path']


async def _login(store, client, host_store):
    from chatgpt_plan_auth import create_authorization_request, async_exchange_code
    old=_load_credentials(store)
    host_id=host_store.ensure_id()
    if old and old.ext_agent_host_id!=host_id:
        raise PlanWorkerError('host_registration_mismatch')
    request=create_authorization_request(
        client_id=old.client_id if old else None,ext_agent_host_id=host_id,
        id_token_hint=old.id_token if old else None,agent_name_hint='PDFTR Companion',
    )
    if request.redirect_uri != 'http://127.0.0.1:1455/auth/callback':
        raise PlanWorkerError('unsupported_oauth_redirect')
    server,result=_read_callback(expected_state=request.state)
    try:
        browser=subprocess.Popen(['xdg-open',request.url],stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                 start_new_session=True)
        # Open browser explicitly: ONLY invoked by the user-initiated `login` CLI.
        if browser.wait(timeout=8) not in (0,):
            raise PlanWorkerError('browser_open_failed')
        await asyncio.to_thread(_wait_for_callback,server,result,timeout=180)
    finally:
        server.server_close()
    if result['path'] is None:
        raise PlanWorkerError('oauth_callback_timed_out')
    params=parse_authorization_callback(result['path'],expected_state=request.state,
                   registration=request.registration,existing_client_id=old.client_id if old else None)
    issued=await async_exchange_code(client,params['code'],request=request,
                        callback_client_id=params['client_id'],callback_state=params['state'])
    if not issued.id_token:
        raise PlanWorkerError('missing_signed_id_token')
    jwks=await _fetch_verified_jwks(client)
    claims=verify_openai_id_token_jwks(issued.id_token,jwks,
                            client_id=params['client_id'],nonce=request.nonce)
    if issued.sub != claims['sub'] or (old and issued.unique_id!=old.unique_id):
        raise PlanWorkerError('oauth_account_switched')
    store.save(issued.as_entry_data())
    return _status(store)


async def _disconnect(store, client):
    old=_load_credentials(store)
    confirmed=False
    if old:
        try:
            discovery=await client.get('https://auth.openai.com/.well-known/openid-configuration',timeout=10)
            discovery.raise_for_status()
            endpoint=discovery.json().get('revocation_endpoint','')
            if endpoint.startswith('https://auth.openai.com/'):
                res=await client.post(endpoint,data={'token':old.refresh_token,
                        'token_type_hint':'refresh_token','client_id':old.client_id},timeout=10)
                confirmed=res.status_code==200
        except Exception:
            pass
    store.clear()
    return {'status':'disconnected','remoteRevocationConfirmed':confirmed}


def validate_credential_host(data, host_id: str) -> None:
    """Never let a copied OS-keyring registration run as a different host."""
    if data is not None and (not isinstance(data, dict) or
                             data.get('ext_agent_host_id') != host_id):
        raise PlanSecurityError('Local host does not match SIWC registration.')


async def process(action, payload=None, *, store=None, host_store=None, client=None):
    import httpx
    store=store or KeyringCredentials()
    host_store=host_store or HostIdentifierStore(
        Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config') / 'pdftr-chatgpt-plan')
    if action=='check-keyring':
        store.check()
        return {'available':True}
    if action=='status':
        return _status(store)
    async def dispatch(http):
        if action=='login': return await _login(store,http,host_store)
        if action=='models': return await _models(store,http)
        if action=='infer': return await _infer(store,http,payload)
        if action=='disconnect': return await _disconnect(store,http)
        raise PlanWorkerError('unknown_action')
    if client is not None:
        return await dispatch(client)
    async with httpx.AsyncClient(timeout=40,trust_env=False,follow_redirects=False) as http:
        return await dispatch(http)


def main():
    action=sys.argv[1] if len(sys.argv)==2 else ''
    try:
        raw=sys.stdin.buffer.read(128*1024+1)
        if len(raw)>128*1024:
            raise PlanWorkerError('request_too_large')
        payload=json.loads(raw or b'{}')
        if not isinstance(payload,dict):
            raise PlanWorkerError('invalid_payload')
        host_store=HostIdentifierStore(
            Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config') / 'pdftr-chatgpt-plan')
        with host_store.lock():
            if action in ('status','models','infer','disconnect'):
                validate_credential_host(KeyringCredentials().load(),host_store.ensure_id())
            result=asyncio.run(process(action,payload,host_store=host_store))
        response={'ok':True,'value':result}
    except PlanWorkerError as exc:
        response={'ok':False,'error':{'code':exc.code}}
    except (PlanSecurityError,PlanStoreError) as exc:
        response={'ok':False,'error':{'code':'credential_security_unavailable'}}
    except (ImportError,ModuleNotFoundError):
        response={'ok':False,'error':{'code':'missing_python_dependency'}}
    except Exception:
        # Never leak OAuth codes, identity tokens, access tokens, source paragraphs or paths.
        response={'ok':False,'error':{'code':'siwc_unavailable'}}
    sys.stdout.write(json.dumps(response,separators=(',',':'),ensure_ascii=False)+'\n')
    return 0 if response['ok'] else 1


if __name__=='__main__':
    raise SystemExit(main())
