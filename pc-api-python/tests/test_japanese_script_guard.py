"""UCD Unihan + domain-lexicon regression for en->ja provider and publication."""
import unittest

from japanese_script_guard import (
    UNICODE_DATA_VERSION,
    detect_chinese_leakage,
    is_chinese_leakage,
    japanese_retry_hints,
    simplified_variant_markers,
)


class JapaneseScriptGuardTests(unittest.TestCase):
    def test_pinned_unicode17_dataset_not_just_original_handwritten_markers(self):
        self.assertEqual(UNICODE_DATA_VERSION, "17.0.0")
        markers = simplified_variant_markers()
        for char in ("谐", "传", "发", "简", "头", "缆", "锚"):
            with self.subTest(char=char):
                self.assertIn(char, markers)
        for japanese_shared in ("国", "学", "数", "後", "会", "伝", "発", "気"):
            with self.subTest(japanese_shared=japanese_shared):
                self.assertNotIn(japanese_shared, markers)

    def test_unihan_single_new_variant_is_rejected(self):
        issues = detect_chinese_leakage("この伝送線路は光缆です。", "This is an optical fiber")
        self.assertTrue(any(x.kind == "unihan_variant" and x.value == "缆" for x in issues))

    def test_shared_han_chinese_technical_terms_require_dictionary(self):
        for chinese, japanese in (
            ("参数", "パラメータ"),
            ("反射系数", "反射係数"),
            ("相位", "位相"),
            ("放大器", "増幅器"),
            ("器件", "素子"),
        ):
            with self.subTest(chinese=chinese):
                issues = detect_chinese_leakage(f"信号の{chinese}を測定する。", "Measure the component.")
                self.assertTrue(any(x.kind == "technical_dictionary" and x.value == chinese for x in issues))
                self.assertIn(japanese, japanese_retry_hints(issues))

    def test_one_chinese_only_glyph_is_enough(self):
        self.assertTrue(is_chinese_leakage("第2谐振器です", "Second resonator."))

    def test_normalizes_compatibility_width_for_dictionary_scan(self):
        self.assertTrue(is_chinese_leakage("測定した全角の参數ではなく、参数です。", "parameter"))
        self.assertFalse(is_chinese_leakage("第２高調波を使用する", "second harmonic"))

    def test_json_unicode_escape_sequences_are_scanned_without_rewriting(self):
        import json
        source = json.dumps({"id": 1, "input": "optical cable"}, ensure_ascii=True)
        output = json.dumps({"id": 1, "output": "光缆"}, ensure_ascii=True)
        self.assertIn(chr(92) + "u7f06", output.lower())
        self.assertTrue(is_chinese_leakage(output, source))
        quoted = json.dumps({"id": 1, "input": "参数"}, ensure_ascii=True)
        unchanged_quote = json.dumps(
            {"id": 1, "input": "参数", "output": "パラメータ"}, ensure_ascii=True
        )
        self.assertFalse(is_chinese_leakage(unchanged_quote, quoted))

    def test_source_quotations_and_json_inputs_are_not_new_leakage(self):
        source = "The historical label was '参数' and '光缆'."
        target = "原文の「参数」と「光缆」を引用する。"
        self.assertEqual(detect_chinese_leakage(target, source), ())
        json_source = '{"id": 0, "input": "参数"}'
        json_target = '{"id": 0, "input": "参数", "output": "パラメータ"}'
        self.assertEqual(detect_chinese_leakage(json_target, json_source), ())

    def test_legitimate_japanese_kanji_and_math_placeholders_are_untouched(self):
        legitimate = "国学数学研究の重要な伝送線路、反射係数、静電容量と第2高調波 <f1> $\\omega_0$。"
        self.assertEqual(detect_chinese_leakage(legitimate, "scientific English"), ())
        self.assertEqual(japanese_retry_hints(()), "")

    def test_scanner_is_read_only_and_limited(self):
        text = "相位 <formula_42> `${x_1}` は参数です"
        self.assertTrue(is_chinese_leakage(text, "phase and parameter"))
        self.assertIn("<formula_42>", text)
        self.assertIn("`${x_1}`", text)


if __name__ == "__main__":
    unittest.main()
