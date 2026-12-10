import asyncio
import datetime as dt
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from starlette.requests import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quota_defer import quota_retry_after_seconds, is_gemini_gateway_route, quota_wait_for_state, request_quota_deferral, gemini_failed_segment_count, router_cache_model
import router


def asgi_request(payload):
    data = json.dumps(payload).encode()
    received = False

    async def receive():
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": data, "more_body": False}
        return {"type": "http.request", "body": b"", "more_body": False}

    return Request({
        "type": "http", "method": "POST", "path": "/router/example/v1/chat/completions",
        "headers": [(b"content-type", b"application/json"), (b"authorization", b"Bearer test-token")],
        "query_string": b"",
        "scheme": "http", "server": ("127.0.0.1", 8081),
    }, receive)


class RouterCacheScopeTests(unittest.TestCase):
    def test_translation_cache_key_stable_only_within_one_job(self):
        first=router_cache_model("job-alpha")
        self.assertEqual(first,router_cache_model("job-alpha"))
        self.assertNotEqual(first,router_cache_model("job-beta"))
        self.assertLessEqual(len(first),20)
        self.assertRegex(first,r"^route-[0-9a-f]{14}$")
        self.assertNotIn("job-alpha",first)


class GeminiFailureAccountingTests(unittest.TestCase):
    def test_only_unresolved_router_requests_block_finished_job(self):
        state={
            "providers":[
                {"id":"gemini","base_url":"https://pdftr.oligami.workers.dev/internal/gemini/v1","provider_type":"openai_compatible"},
                {"id":"other","base_url":"https://other.example/v1","provider_type":"openai_compatible"},
            ],
            "stats":{
                "gemini":{"failure_count":2,"success_count":31,"last_http_status":200},
                "other":{"failure_count":7,"success_count":0},
            },
            "router_request_outcomes": {"failed-a": False, "failed-b": False, "completed": True},
        }
        self.assertEqual(gemini_failed_segment_count(state,router_used=True),2)
        self.assertEqual(gemini_failed_segment_count(state,router_used=False),0)

    def test_recovered_http_errors_do_not_mean_missing_translations(self):
        state = {
            "providers": [{"id": "g", "base_url": "https://pdftr.oligami.workers.dev/internal/gemini/v1"}],
            "stats": {"g": {"failure_count": 2, "success_count": 3}},
            "router_request_outcomes": {"unit-one": True, "unit-two": True},
        }
        self.assertEqual(gemini_failed_segment_count(state, router_used=True), 0)

    def test_unrecovered_request_not_hidden_by_later_success(self):
        state = {
            "providers": [{"id": "g", "base_url": "https://pdftr.oligami.workers.dev/internal/gemini/v1"}],
            "stats": {"g": {"failure_count": 1, "success_count": 2}},
            "router_request_outcomes": {"failed-unit": False, "other-unit": True},
        }
        self.assertEqual(gemini_failed_segment_count(state, router_used=True), 1)

    def test_legacy_missing_request_ledger_never_publishes_failed_gemini_segments(self):
        state={
            "providers":[
                {"id":"gemini","base_url":"https://pdftr.oligami.workers.dev/internal/gemini/v1"},
                {"id":"other","base_url":"https://backup.example/v1"},
            ],
            "stats":{"gemini":{"failure_count":2,"success_count":1},
                     "other":{"failure_count":4}},
        }
        self.assertEqual(gemini_failed_segment_count(state,router_used=True),2)
        state["router_request_outcomes"]={}
        self.assertEqual(gemini_failed_segment_count(state,router_used=True),2)
        state["router_request_outcomes"]={"resolved":True}
        self.assertEqual(gemini_failed_segment_count(state,router_used=True),0)
        state["router_request_outcomes"]={"missing":False}
        self.assertEqual(gemini_failed_segment_count(state,router_used=True),1)

    def test_non_gateway_and_invalid_stats_do_not_trigger_gemini_failure(self):
        cases=[
            None,{},{"providers":[],"stats":{}},
            {"providers":[{"id":"other","base_url":"https://other.example/v1"}],"stats":{"other":{"failure_count":15}}},
            {"providers":[{"id":"g","base_url":"https://pdftr.oligami.workers.dev/internal/gemini/v1"}],"stats":{"g":{"failure_count":-1}}},
            {"providers":[{"id":"g","base_url":"https://pdftr.oligami.workers.dev/internal/gemini/v1"}],"stats":{"g":{"failure_count":"3"}}},
        ]
        for state in cases:
            with self.subTest(state=state):
                self.assertEqual(gemini_failed_segment_count(state,router_used=True),0)


class RouterTerminalOutcomesTests(unittest.TestCase):
    def _run_synthetic(self, responses, messages, providers=None):
        async def run():
            recorded = []
            real_client = httpx.AsyncClient

            def transport(request):
                recorded.append(str(request.url))
                status = responses[len(recorded) - 1]
                return httpx.Response(status, json={"choices": [{"message": {"content": "訳文"}}]}, request=request)

            def new_client(*args, **kwargs):
                return real_client(transport=httpx.MockTransport(transport), **kwargs)

            state = {
                "token": "test-token",
                "providers": providers or [{
                    "id": "gateway", "base_url": "https://pdftr.oligami.workers.dev/internal/gemini/v1",
                    "api_key": "opaque", "model": "gemini-3.1-flash-lite",
                }],
                "stats": {}, "consecutive_router_failures": 0,
            }
            router.ROUTER_STATES["example"] = state
            try:
                with patch.object(router, "is_public_provider_url", return_value=True), patch.object(router.httpx, "AsyncClient", new_client):
                    statuses = []
                    for content in messages:
                        reply = await router.handle_router_request("example", asgi_request({
                            "model": "router", "stream": False,
                            "messages": [{"role": "user", "content": content}],
                        }), "test-token")
                        statuses.append(reply.status_code)
                return statuses, state, recorded
            finally:
                router.ROUTER_STATES.pop("example", None)
        return asyncio.run(run())

    def test_gateway_failure_then_same_request_success_does_not_switch(self):
        codes, state, called = self._run_synthetic([500, 200], ["same-unit", "same-unit"])
        self.assertEqual(codes, [500, 200])
        self.assertEqual(len(called), 2)
        self.assertEqual(state["stats"]["gateway"]["failure_count"], 1)
        self.assertEqual(gemini_failed_segment_count(state, router_used=True), 0)

    def test_unrelated_success_must_not_hide_unrecovered_request(self):
        codes, state, _ = self._run_synthetic([500, 200], ["failed-unit", "other-unit"])
        self.assertEqual(codes, [500, 200])
        self.assertEqual(gemini_failed_segment_count(state, router_used=True), 1)

    def test_fallback_success_in_one_router_call_is_not_incomplete(self):
        providers = [
            {"id": "gateway", "base_url": "https://pdftr.oligami.workers.dev/internal/gemini/v1"},
            {"id": "backup", "base_url": "https://backup.example/v1"},
        ]
        codes, state, called = self._run_synthetic([500, 200], ["unit"], providers)
        self.assertEqual(codes, [200])
        self.assertEqual(len(called), 2)
        self.assertEqual(state["stats"]["gateway"]["failure_count"], 1)
        self.assertEqual(gemini_failed_segment_count(state, router_used=True), 0)


class QuotaDeferTests(unittest.TestCase):
    def test_retry_after_header_and_bounded_defaults(self):
        self.assertEqual(quota_retry_after_seconds("3600"), 3600)
        self.assertEqual(quota_retry_after_seconds("0"), 60)
        self.assertEqual(quota_retry_after_seconds("99999999"), 604800)
        self.assertEqual(quota_retry_after_seconds("none"), 900)
        self.assertEqual(quota_retry_after_seconds(None), 900)
        now = dt.datetime(2026, 11, 24, 7, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(quota_retry_after_seconds("Tue, 24 Nov 2026 08:15:00 GMT", now=now), 4500)

    def test_gateway_url_exact_match(self):
        self.assertTrue(is_gemini_gateway_route("https://pdftr.oligami.workers.dev/internal/gemini/v1/"))
        self.assertFalse(is_gemini_gateway_route("https://pdftr.oligami.workers.dev.evil.test/internal/gemini/v1"))
        self.assertFalse(is_gemini_gateway_route("https://other.example/v1"))

    def test_cancelled_job_refuses_new_provider_http_calls(self):
        async def run():
            calls=[]
            real_client=httpx.AsyncClient
            def responder(request):
                calls.append(str(request.url))
                return httpx.Response(200,json={"choices":[{"message":{"content":"fake result"}}]},request=request)
            def new_client(*a,**kw):
                return real_client(transport=httpx.MockTransport(responder),**kw)
            router.ROUTER_STATES["example"]={
               "token":"test-token", "cancel_requested":True,
               "providers":[{"id":"gateway","base_url":"https://pdftr.oligami.workers.dev/internal/gemini/v1",
                             "api_key":"synthetic","model":"gemini-3.1-flash-lite"}],
               "stats":{},"consecutive_router_failures":0,
            }
            try:
                with patch.object(router,"is_public_provider_url",return_value=True),patch.object(router.httpx,"AsyncClient",new_client):
                    result=await router.handle_router_request("example",asgi_request({"model":"router","messages":[{"role":"user","content":"synthetic"}]}),"test-token")
                self.assertEqual(result.status_code,409)
                self.assertEqual(calls,[])
            finally:
                router.ROUTER_STATES.pop("example",None)
        asyncio.run(run())

    def test_quota_429_pauses_route_without_calling_other_provider(self):
        async def run():
            real_client = httpx.AsyncClient
            called = []

            def transport(request):
                called.append(str(request.url))
                return httpx.Response(429, json={"error": {"code": "free_weekly_quota_exhausted"}},
                                      headers={"Retry-After": "3600"}, request=request)

            def new_client(*a, **kw):
                return real_client(transport=httpx.MockTransport(transport), **kw)

            async def allow_url(_url):
                return True

            router.ROUTER_STATES["example"] = {
                "token": "test-token",
                "providers": [
                    {"id": "gateway", "base_url": "https://pdftr.oligami.workers.dev/internal/gemini/v1",
                     "api_key": "opaque", "model": "gemini-3.1-flash-lite", "display_name": "Gemini Gateway"},
                    {"id": "backup", "base_url": "https://backup.example/v1",
                     "api_key": "opaque", "model": "other-model", "display_name": "Backup"},
                ],
                "stats": {}, "consecutive_router_failures": 0, "quota_defer_event": asyncio.Event(),
            }
            try:
                with patch.object(router, "is_public_provider_url", allow_url), patch.object(router.httpx, "AsyncClient", new_client):
                    reply = await router.handle_router_request("example", asgi_request({"model": "router", "stream": False,
                        "messages": [{"role": "user", "content": "Translate"}]}), "test-token")
                self.assertEqual(reply.status_code, 429)
                self.assertEqual(reply.headers.get("Retry-After"), "3600")
                self.assertEqual(len(called), 1)
                self.assertEqual(router.ROUTER_STATES["example"]["quota_defer_seconds"], 3600)
                self.assertTrue(router.ROUTER_STATES["example"]["quota_defer_event"].is_set())
                self.assertEqual(router.ROUTER_STATES["example"]["stats"]["gateway"]["rate_limit_count"], 1)
            finally:
                router.ROUTER_STATES.pop("example", None)

        asyncio.run(run())

    def test_followup_segment_after_quota_failure_is_rejected_without_another_provider_call(self):
        async def run():
            calls=[]
            real_client=httpx.AsyncClient
            def transport(request):
                calls.append(str(request.url))
                return httpx.Response(200, json={"choices": [{"message": {"content": "訳文"}}]}, request=request)
            def new_client(*a, **kw):
                return real_client(transport=httpx.MockTransport(transport), **kw)
            router.ROUTER_STATES["example"]={
                "token":"test-token", "providers":[
                    {"id":"gateway", "base_url":"https://pdftr.oligami.workers.dev/internal/gemini/v1",
                     "api_key":"opaque", "model":"gemini-3.1-flash-lite"},
                ], "stats":{}, "consecutive_router_failures":1,
                "quota_defer_seconds":1800,
            }
            try:
                with patch.object(router, "is_public_provider_url", return_value=True), patch.object(router.httpx,"AsyncClient",new_client):
                    response=await router.handle_router_request("example",asgi_request({
                      "model":"router","stream":False,"messages":[{"role":"user","content":"Translate"}]
                    }),"test-token")
                self.assertEqual(response.status_code,429)
                self.assertEqual(response.headers.get("Retry-After"),"1800")
                self.assertEqual(calls,[])
                self.assertEqual(router.ROUTER_STATES["example"]["quota_defer_seconds"],1800)
            finally:
                router.ROUTER_STATES.pop("example",None)
        asyncio.run(run())

    def test_late_segment_success_must_not_clear_prior_quota_exhaustion(self):
        async def run():
            real_client = httpx.AsyncClient

            def respond_success_after_parallel_429(request):
                router.ROUTER_STATES["example"]["quota_defer_seconds"] = 900
                return httpx.Response(200, json={"choices": [{"message": {"content": "訳文"}}]}, request=request)

            def new_client(*a, **kw):
                return real_client(transport=httpx.MockTransport(respond_success_after_parallel_429), **kw)

            async def allow_url(_url):
                return True

            router.ROUTER_STATES["example"] = {
                "token": "test-token",
                "providers": [{"id": "gateway", "base_url": "https://pdftr.oligami.workers.dev/internal/gemini/v1",
                               "api_key": "opaque", "model": "gemini-3.1-flash-lite"}],
                "stats": {}, "consecutive_router_failures": 1
            }
            try:
                with patch.object(router, "is_public_provider_url", allow_url), patch.object(router.httpx, "AsyncClient", new_client):
                    reply = await router.handle_router_request("example", asgi_request({"model": "router", "stream": False,
                        "messages": [{"role": "user", "content": "Translate"}]}), "test-token")
                self.assertEqual(reply.status_code, 200)
                self.assertEqual(router.ROUTER_STATES["example"]["quota_defer_seconds"], 900)
            finally:
                router.ROUTER_STATES.pop("example", None)

        asyncio.run(run())



class Provider503DeferralTests(unittest.TestCase):
    def _run_503(self, *, base_url="https://pdftr.oligami.workers.dev/internal/gemini/v1", retry_after="1", with_backup=True):
        async def run():
            calls = []
            real_client = httpx.AsyncClient

            def respond(request):
                calls.append(str(request.url))
                return httpx.Response(
                    503,
                    json={"error":{"code":"upstream_error","message":"Gemini request failed"}},
                    headers={"Retry-After":retry_after} if retry_after is not None else {},
                    request=request,
                )

            def new_client(*args, **kwargs):
                return real_client(transport=httpx.MockTransport(respond), **kwargs)

            state={
                "token":"test-token",
                "providers":[{"id":"gateway","base_url":base_url,
                               "api_key":"synthetic","model":"gemini-3.1-flash-lite"}],
                "stats":{},"consecutive_router_failures":0,
                "quota_defer_event":asyncio.Event(),
            }
            if with_backup:
                state["providers"].append({
                    "id":"backup","base_url":"https://backup.example/v1",
                    "api_key":"synthetic","model":"backup-model",
                })
            router.ROUTER_STATES["example"]=state
            try:
                with patch.object(router,"is_public_provider_url",return_value=True),patch.object(router.httpx,"AsyncClient",new_client):
                    payload=asgi_request({
                        "model":"router","stream":False,
                        "messages":[{"role":"user","content":"synthetic"}],
                    })
                    first=await router.handle_router_request("example",payload,"test-token")
                    second=await router.handle_router_request(
                        "example",asgi_request({"model":"router","stream":False,
                                                  "messages":[{"role":"user","content":"synthetic2"}]}),
                        "test-token",
                    )
                return first,second,state,calls
            finally:
                router.ROUTER_STATES.pop("example",None)
        return asyncio.run(run())

    def test_gateway_503_retry_after_defers_and_stops_other_upstream_calls(self):
        first,second,state,calls=self._run_503()
        self.assertEqual(first.status_code,503)
        self.assertEqual(second.status_code,503)
        self.assertEqual(len(calls),1,"never switch providers or spend more requests after retryable 503")
        self.assertEqual(state.get("quota_defer_reason"),"provider_unavailable")
        self.assertEqual(state.get("quota_defer_seconds"),900)
        self.assertTrue(state["quota_defer_event"].is_set())

    def test_503_without_retry_hint_does_not_claim_capacity_deferral(self):
        _,_,state,calls=self._run_503(retry_after=None,with_backup=False)
        self.assertIsNone(state.get("quota_defer_seconds"))
        self.assertFalse(state["quota_defer_event"].is_set())
        self.assertEqual(len(calls),2)

    def test_503_from_non_gateway_does_not_gain_trusted_defer_privileges(self):
        _,_,state,calls=self._run_503(
            base_url="https://other.example/v1",retry_after="1",with_backup=False
        )
        self.assertIsNone(state.get("quota_defer_seconds"))
        self.assertFalse(state["quota_defer_event"].is_set())
        self.assertEqual(len(calls),2)


class AgentQuotaDeferralTests(unittest.IsolatedAsyncioTestCase):
    async def test_post_defer_transitions_running_job_to_queued(self):
        seen = []
        def reply(request):
            seen.append(request)
            return httpx.Response(200, json={"ok": True, "status": "queued",
                                            "deferred_until": "2026-11-25T00:00:00.000Z"}, request=request)
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            await request_quota_deferral(client, "https://worker.example", "agent-secret",
                                         "job_1", 3600, worker_id="worker-1", claimed_at="2026-11-24T07:00:00.000Z")
        self.assertEqual(len(seen), 1)
        self.assertEqual(str(seen[0].url), "https://worker.example/agent/jobs/job_1/defer")
        self.assertEqual(seen[0].headers["authorization"], "Bearer agent-secret")
        self.assertEqual(json.loads(seen[0].content), {
            "reason": "quota_exhausted", "retry_after_seconds": 3600,
            "worker_id": "worker-1", "claimed_at": "2026-11-24T07:00:00.000Z"
        })

    async def test_provider_outage_deferral_uses_specific_typed_reason(self):
        recorded=[]
        def reply(request):
            recorded.append(json.loads(request.content))
            return httpx.Response(200,json={"ok":True,"status":"queued"},request=request)
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            await request_quota_deferral(
                client,"https://worker.example","agent-secret",
                "job_outage",900,worker_id="test-agent",
                claimed_at="2026-12-10T10:00:00.000Z",
                reason="provider_unavailable",
            )
        self.assertEqual(recorded[0]["reason"],"provider_unavailable")
        self.assertEqual(recorded[0]["retry_after_seconds"],900)

    async def test_deferral_rejects_failed_or_ambiguous_worker_response(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(
                lambda request: httpx.Response(409, json={"error": "job_not_deferrable"}, request=request))) as client:
            with self.assertRaises(httpx.HTTPStatusError):
                await request_quota_deferral(client, "https://worker.example", "secret", "job_2", 900, worker_id="worker-1", claimed_at="2026-11-24T07:00:00.000Z")
        async with httpx.AsyncClient(transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"ok": False}, request=request))) as client:
            with self.assertRaises(RuntimeError):
                await request_quota_deferral(client, "https://worker.example", "secret", "job_2", 900, worker_id="worker-1", claimed_at="2026-11-24T07:00:00.000Z")

    async def test_only_authenticated_gemini_quota_state_requests_job_pause(self):
        self.assertEqual(quota_wait_for_state({"quota_defer_seconds": 3600}, router_used=True), 3600)
        self.assertIsNone(quota_wait_for_state({"quota_defer_seconds": 3600}, router_used=False))
        self.assertIsNone(quota_wait_for_state({}, router_used=True))
        self.assertIsNone(quota_wait_for_state({"quota_defer_seconds": "900"}, router_used=True))
        self.assertIsNone(quota_wait_for_state({"quota_defer_seconds": 604801}, router_used=True))


if __name__ == "__main__":
    unittest.main()
