"""Optional, synthetic OS Secret Service write/read/delete acceptance.

NEVER touches the PDFTR OAuth attribute tuple or a real account. Requires
PDFTR_REAL_KEYRING_SMOKE=1; not part of ordinary test suite side effects.
"""
import os
from pathlib import Path
import sys
from uuid import uuid4
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'python'))
from plan_store import KeyringCredentials


@unittest.skipUnless(os.environ.get('PDFTR_REAL_KEYRING_SMOKE') == '1',
                     'Opt-in test requires an unlocked user-owned Secret Service keyring')
class RealKeyringSmoke(unittest.TestCase):
    def test_synthetic_scoped_keyring_roundtrip_and_clean_removal(self):
        unique = 'pdftr-siwc-smoke-' + uuid4().hex
        class Probe(KeyringCredentials):
            ATTRS = ('application', unique, 'purpose', 'noncredential-test')
        store = Probe()
        record = {'access_token': 'synthetic-not-real', 'refresh_token': 'synthetic-not-real',
                  'id_token': 'synthetic-not-real'}
        try:
            self.assertIsNone(store.load())
            store.save(record)
            self.assertEqual(store.load(), record)
        finally:
            store.clear()
        self.assertIsNone(store.load())
