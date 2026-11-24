"""Cache SQL archive requires an audited pdf2zh-next/BabelDOC schema version."""
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]

class CacheSchemaDependencyTests(unittest.TestCase):
    def test_translation_cache_schema_versions_are_explicitly_pinned(self):
        deps={(line.strip().lower()) for line in (ROOT/'pc-api-python/requirements.txt').read_text().splitlines()
              if line.strip() and not line.strip().startswith('#')}
        self.assertIn('pdf2zh-next==2.10.2',deps)
        self.assertIn('babeldoc==0.7.1',deps)
        self.assertIn('cryptography>=43,<47',deps)

if __name__=='__main__':
    unittest.main()
