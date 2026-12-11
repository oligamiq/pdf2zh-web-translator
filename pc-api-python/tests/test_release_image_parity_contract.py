"""Source release must reproduce the currently verified PDFTR native patches.

Static fail-closed checks prevent a generic pip-only Dockerfile from silently
removing BabelDOC math/CMap/glossary patches and Japanese free-engine guards.
"""
import hashlib
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class VerifiedImageBuildContractTests(unittest.TestCase):
    def test_dockerfile_builds_pinned_babeldoc_native_and_vendor_patches(self):
        dockerfile = (ROOT / 'Dockerfile').read_text(encoding='utf-8')
        for required in (
            'FROM rust:1.98-bookworm AS babeldoc-native',
            'ARG BABELDOC_BASE_COMMIT=d922e2b0c5a353bde8731921eb442c07ae75849d',
            'COPY babeldoc-patches/babeldoc-0.7.1-inline-image-math.patch',
            'git apply --check',
            'COPY vendor_patches/patch_siliconflowfree.py',
            'RUN python /tmp/patch_siliconflowfree.py',
            'COPY babeldoc-patches/babeldoc-0.7.1-prose-ligature-bbox.patch',
            'git apply --check /tmp/prose-ligature-bbox.patch',
            'COPY --from=babeldoc-native /build/babeldoc/rust/target/release/lib_rust_il.so',
            'COPY --from=babeldoc-native /build/babeldoc/babeldoc/format/pdf/translation_config.py',
            'COPY --from=babeldoc-native /build/babeldoc/babeldoc/format/pdf/document_il/backend/pdf_creater.py',
        ):
            with self.subTest(required=required):
                self.assertIn(required, dockerfile)

    def test_babeldoc_patch_matches_reviewed_release_sha256(self):
        patch = ROOT / 'babeldoc-patches' / 'babeldoc-0.7.1-inline-image-math.patch'
        self.assertEqual(
            hashlib.sha256(patch.read_bytes()).hexdigest(),
            '2374f5d9d48154e0e90deb88d61c9d2694813b31a1c4f433f5642f3400fb9d76',
        )

    def test_native_rebuild_reapplies_japanese_python_cmap_and_glossary_priority(self):
        dockerfile = (ROOT / 'Dockerfile').read_text(encoding='utf-8')
        patch = ROOT / 'babeldoc-patches' / 'babeldoc-0.7.1-japanese-cmap-glossary.patch'
        self.assertTrue(patch.is_file(), 'Python CMap/glossary overrides must survive Rust ligature rebuild')
        content = patch.read_text(encoding='utf-8')
        self.assertIn('babeldoc/format/pdf/document_il/backend/pdf_creater.py', content)
        self.assertIn('babeldoc/format/pdf/translation_config.py', content)
        self.assertEqual(
            hashlib.sha256(patch.read_bytes()).hexdigest(),
            '870d2ae68b33c43ebbe5b73e4d5fe7d0cce579b0ad4991c2b9d39eb016c9d1db',
        )
        self.assertIn('git apply --check /tmp/japanese-cmap-glossary.patch', dockerfile)
        self.assertIn('git apply /tmp/japanese-cmap-glossary.patch', dockerfile)

    def test_ligature_patch_matches_current_production_release(self):
        patch = ROOT / 'babeldoc-patches' / 'babeldoc-0.7.1-prose-ligature-bbox.patch'
        self.assertEqual(
            hashlib.sha256(patch.read_bytes()).hexdigest(),
            '4f88750b91023fb0dff079141da6837c3c43c952238315af5531c809b24764f3',
        )

    def test_footnote_layout_patch_is_verified_after_all_previous_fixes(self):
        dockerfile = (ROOT / 'Dockerfile').read_text(encoding='utf-8')
        patch = ROOT / 'babeldoc-patches' / 'babeldoc-0.7.1-grazing-fallback-layout.patch'
        self.assertTrue(patch.is_file(), 'Do not silently lose the footnote ownership repair')
        self.assertEqual(
            hashlib.sha256(patch.read_bytes()).hexdigest(),
            'b429f238f7b0b5c0f589ab303223787621d69ea5b4da8444d1894cfa90f3297e',
        )
        self.assertIn('COPY babeldoc-patches/babeldoc-0.7.1-grazing-fallback-layout.patch', dockerfile)
        self.assertIn('git apply --check /tmp/grazing-fallback-layout.patch', dockerfile)
        self.assertIn('git apply /tmp/grazing-fallback-layout.patch', dockerfile)
        self.assertLess(
            dockerfile.index('git apply /tmp/japanese-cmap-glossary.patch'),
            dockerfile.index('git apply /tmp/grazing-fallback-layout.patch'),
            'Do not re-order or replace the existing math/ligature/Japanese patches',
        )

    def test_vendor_script_refuses_unreviewed_upstream(self):
        import importlib.util
        script = ROOT / 'vendor_patches' / 'patch_siliconflowfree.py'
        spec = importlib.util.spec_from_file_location('pdftr_vendor_patch', script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with self.assertRaisesRegex(RuntimeError, 'Unexpected pdf2zh-next'):
            module.patch_source(b'not the pinned upstream file')


if __name__ == '__main__':
    unittest.main()
