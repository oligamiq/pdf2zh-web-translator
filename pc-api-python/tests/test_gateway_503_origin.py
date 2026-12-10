"""Gateway 503 classification: fixed labels only, never provider error details."""
import asyncio
import io
import logging
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_quota_defer import asgi_request
import router

GATEWAY = "https://pdftr.oligami.workers.dev/internal/gemini/v1"


class SafeGateway503Tests(unittest.TestCase):
    def test_fixed_allowlist_only(self):
        from router import safe_gateway_503_code
        for code in ("upstream_error", "capacity_busy", "coordinator_unavailable",
                     "model_catalog_unavailable", "retry_deadline_exceeded"):
            data = ('{"error":{"code":"' + code + '","message":"secret-canary"}}').encode()
            self.assertEqual(safe_gateway_503_code(data), code)
        for raw in (b'{"error":{"code":"arbitrary-secret","message":"no"}}',
                    b'{"error":{"code":123}}', b'{"error":null}', b'not-json',
                    b'{"error":{"code":"upstream_error"}}' + b' ' * 5000, None):
            self.assertEqual(safe_gateway_503_code(raw), "unknown")

    def _run(self, *, base_url=GATEWAY, code="upstream_error"):
        async def go():
            calls = []
            real = httpx.AsyncClient
            def respond(request):
                calls.append(str(request.url))
                return httpx.Response(503, json={"error":{
                    "code":code, "message":"SECRET-CANARY-DO-NOT-LOG-OR-RETURN"}},
                    headers={"Retry-After":"1"}, request=request)
            def client(*args, **kwargs):
                return real(transport=httpx.MockTransport(respond), **kwargs)
            state = {"token":"test-token", "quota_defer_event":asyncio.Event(),
                     "providers":[{"id":"g", "base_url":base_url,
                                   "api_key":"opaque", "model":"gemini-3.1-flash-lite"}],
                     "stats":{}, "consecutive_router_failures":0}
            router.ROUTER_STATES["example"]=state
            try:
                sink=io.StringIO()
                handler=logging.StreamHandler(sink)
                prior_level=router.logger.level
                router.logger.addHandler(handler)
                router.logger.setLevel(logging.INFO)
                try:
                    with patch.object(router,"is_public_provider_url",return_value=True), \
                         patch.object(router.httpx,"AsyncClient",client):
                        result=await router.handle_router_request("example",asgi_request({
                            "model":"router","stream":False,
                            "messages":[{"role":"user","content":"synthetic test"}]}
                        ),"test-token")
                finally:
                    router.logger.removeHandler(handler)
                    router.logger.setLevel(prior_level)
                return result,state,calls,sink.getvalue()
            finally:
                router.ROUTER_STATES.pop("example",None)
        return asyncio.run(go())

    def test_exact_gateway_503_carries_sanitized_origin_without_exposing_message(self):
        response,state,calls,logged=self._run(code="upstream_error")
        self.assertEqual(response.status_code,503)
        self.assertEqual(len(calls),1)
        self.assertEqual(state.get("gateway_503_origin"),"upstream_error")
        self.assertIn("pdftr_gateway_503_origin=upstream_error",logged)
        self.assertNotIn("SECRET-CANARY",logged)
        self.assertNotIn("SECRET-CANARY",response.body.decode())

    def test_503_from_another_provider_cannot_set_gateway_origin(self):
        response,state,calls,logged=self._run(base_url="https://other.example/v1")
        self.assertEqual(response.status_code,503)
        self.assertNotIn("gateway_503_origin",state)
        self.assertNotIn("pdftr_gateway_503_origin",logged)

    def test_unknown_code_never_appears_unfiltered(self):
        response,state,calls,logged=self._run(code="arbitrary-secret-code")
        self.assertEqual(response.status_code,503)
        self.assertEqual(state.get("gateway_503_origin"),"unknown")
        self.assertNotIn("arbitrary-secret-code",logged)


if __name__ == "__main__":
    unittest.main()
