import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from local_pdf_driver import local_endpoint, load_local_proxy_key, make_settings, validate_bridge_result  # noqa: E402


class FakeSettings:
    def __init__(self, **kwargs):
        self.configuration = kwargs

    def validate_settings(self):
        return True


class LocalPDFDriverTests(unittest.TestCase):
    def test_endpoint_must_be_same_host_loopback(self):
        self.assertEqual(local_endpoint('http://127.0.0.1:18789/v1'),
                         'http://127.0.0.1:18789/v1')
        for url in [
            'https://example.com/v1',
            'http://localhost:18789/v1',  # use explicit IPv4 loopback only
            'http://127.0.0.2:18789/v1',
            'http://127.0.0.1:18789@evil.test/v1',
            'http://127.0.0.1:18789/redirect',
            'http://127.0.0.1:18789/v1?x=1',
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                local_endpoint(url)

    def test_proxy_key_must_be_owner_only_regular_file(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'key'
            file.write_text('temporary-proxy-secret\n', encoding='utf-8')
            file.chmod(0o600)
            self.assertEqual(load_local_proxy_key(file), 'temporary-proxy-secret')
            file.chmod(0o644)
            with self.assertRaises(PermissionError):
                load_local_proxy_key(file)
            file.chmod(0o600)
            link = Path(directory) / 'link'
            link.symlink_to(file)
            with self.assertRaises(PermissionError):
                load_local_proxy_key(link)

    def test_configuration_routes_only_to_local_companion(self):
        with tempfile.TemporaryDirectory() as directory:
            data = make_settings(FakeSettings, str(Path(directory) / 'result'),
                'http://127.0.0.1:18789/v1', 'proxy-secret', 1)
            self.assertEqual(data.configuration['translate_engine_settings'], {
                'translate_engine_type': 'OpenAICompatible',
                'openai_compatible_model': 'pdftr-siwc',
                'openai_compatible_base_url': 'http://127.0.0.1:18789/v1',
                'openai_compatible_api_key': 'proxy-secret',
            })
            tr = data.configuration['translation']
            self.assertEqual(tr['lang_in'], 'en')
            self.assertEqual(tr['lang_out'], 'ja')
            self.assertEqual(tr['pool_max_workers'], 1)
            self.assertEqual(tr['term_pool_max_workers'], 1)
            self.assertTrue(tr['ignore_cache'])
            self.assertTrue(tr['no_auto_extract_glossary'])

    def test_bridge_counters_must_show_no_rejections_and_at_least_one_success(self):
        initial = {"instanceId": "test-1", "modelAlias": "pdftr-siwc",
                   "successfulResponses": 0, "rejectedResponses": 0, "requestsMade": 0}
        accepted = dict(initial, successfulResponses=6, requestsMade=6)
        self.assertEqual(validate_bridge_result(initial, accepted), 6)
        with self.assertRaisesRegex(RuntimeError, "reject|failed|incomplete"):
            validate_bridge_result(initial, dict(accepted, rejectedResponses=5))
        with self.assertRaisesRegex(RuntimeError, "success|incomplete"):
            validate_bridge_result(initial, dict(initial))
        with self.assertRaisesRegex(RuntimeError, "restart|instance"):
            validate_bridge_result(initial, dict(accepted, instanceId="test-2"))
        with self.assertRaisesRegex(RuntimeError, "invalid|counter"):
            validate_bridge_result(initial, dict(accepted, rejectedResponses=-1))

    def test_workers_are_bounded(self):
        with self.assertRaises(ValueError):
            make_settings(FakeSettings, '/tmp/result', 'http://127.0.0.1:18789/v1',
                          'secret', 0)
        with self.assertRaises(ValueError):
            make_settings(FakeSettings, '/tmp/result', 'http://127.0.0.1:18789/v1',
                          'secret', 2)


if __name__ == '__main__':
    unittest.main()
