"""Regression tests for the prompt-only Japanese decimal preservation trial."""

import ast
import pathlib
import sys
import unittest

PC = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PC))

from numeric_translation_prompt import with_numeric_fidelity_prompt


class NumericFidelityPromptTests(unittest.TestCase):
    def test_japanese_prompt_keeps_decimal_scientific_literals(self):
        original = {"lang_in": "en", "lang_out": "ja", "output": "/tmp/pdftr-test"}
        result = with_numeric_fidelity_prompt(original)
        self.assertEqual(original, {"lang_in": "en", "lang_out": "ja", "output": "/tmp/pdftr-test"})
        self.assertIsNot(result, original)
        self.assertEqual(result["output"], original["output"])
        prompt = result["custom_system_prompt"]
        for preserved in ("3.56", "1.26", "S/m", "H/m", "U+002E", "U+3002", "10^7", "10^-6"):
            with self.subTest(preserved=preserved):
                self.assertIn(preserved, prompt)
        self.assertIn("professional Japanese native translator", prompt)
        self.assertIn("Do not", prompt)
        self.assertNotIn("3。56", prompt)
        self.assertNotIn("1。26", prompt)

    def test_existing_custom_prompt_preserved(self):
        source = {"lang_out": "ja", "custom_system_prompt": "Keep text in academic style."}
        result = with_numeric_fidelity_prompt(source)
        self.assertTrue(result["custom_system_prompt"].startswith("Keep text in academic style."))
        self.assertIn("3.56", result["custom_system_prompt"])
        self.assertEqual(source["custom_system_prompt"], "Keep text in academic style.")

    def test_non_japanese_languages_not_modified(self):
        for lang in ("en", "zh", "ko"):
            with self.subTest(lang=lang):
                source = {"lang_out": lang, "output": "/tmp/out"}
                self.assertEqual(with_numeric_fidelity_prompt(source), source)

    def test_both_job_constructors_use_prompt_settings(self):
        tree = ast.parse((PC / "main.py").read_text(encoding="utf-8"))
        settings_calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                          and isinstance(n.func, ast.Name) and n.func.id == "SettingsModel"]
        self.assertEqual(len(settings_calls), 2)
        for call in settings_calls:
            translated = next(k.value for k in call.keywords if k.arg == "translation")
            self.assertIsInstance(translated, ast.Call)
            self.assertEqual(translated.func.id, "with_numeric_fidelity_prompt")


if __name__ == "__main__":
    unittest.main()
