"""Fail-closed contract for an experimental, never auto-deployed thin PDFTR image."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = ROOT / "pc-api-python/Dockerfile.thin-grazing-poc"
WORKFLOW = ROOT / ".github/workflows/pdftr-thin-compat-poc.yml"
OLD = "ghcr.io/oligamiq/pdf2zh-web-translator/pc-api@sha256:44420d2a7d1313a6fe5677ced74275f761720324bbb3edcaa1867c04f8d40a92"
NEW = "ghcr.io/oligamiq/pdf2zh-web-translator/pc-api@sha256:38c133e3055f72d2a060ea116b91d2947cfa146f786bd49bb12a44b0280305ab"
SHA = "5a6f215fe29865c9c336c2e7eb942b6aab6c6c57"
BRANCH = "pdftr/experimental-thin-ghost-patch-20261212"
TAG = "ghcr.io/oligamiq/pdf2zh-web-translator/pc-api:thin-compat-poc-5a6f215-20261212"
BINARY = "/usr/local/lib/python3.11/site-packages/babeldoc/_rust_il.abi3.so"


class ThinPocContract(unittest.TestCase):
    def test_dockerfile_is_only_exact_binary_copy_from_pinned_image(self):
        self.assertTrue(DOCKERFILE.is_file(), "Create non-production Dockerfile only after RED")
        s = DOCKERFILE.read_text()
        self.assertIn("ARG OLD_IMAGE=" + OLD, s)
        self.assertIn("ARG NEW_IMAGE=" + NEW, s)
        self.assertIn("COPY --from=fixed_rust " + BINARY + " " + BINARY, s)
        self.assertIn("ENV GIT_SHA=" + SHA, s)
        self.assertEqual(s.count("COPY "), 1)
        self.assertNotIn("RUN pip install", s)

    def test_workflow_is_branch_only_no_production_deployment(self):
        self.assertTrue(WORKFLOW.is_file(), "Create independent branch-only CI after RED")
        s = WORKFLOW.read_text()
        self.assertIn(BRANCH, s)
        self.assertIn("thin-compat-poc-5a6f215-20261212", s)
        self.assertIn("permissions:", s)
        self.assertIn("packages: write", s)
        self.assertIn("pip freeze", s)
        self.assertIn("sha256sum", s)
        self.assertIn("RootFS.Layers", s)
        self.assertIn("git_sha", s)
        self.assertIn("docker push", s)
        self.assertNotIn("workflow_call:", s)
        self.assertNotIn("workflow_dispatch:", s)
        self.assertNotIn("deploy-backend", s)
        self.assertNotIn(":production", s)
        self.assertNotIn(":stable", s)


if __name__ == "__main__":
    unittest.main()
