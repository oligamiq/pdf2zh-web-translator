import unittest


class SiliconflowJapaneseLanguageTests(unittest.TestCase):
    def test_native_translator_uses_explicit_japanese_language_name(self):
        from pdf2zh_next.translator.translator_impl.siliconflowfree import (
            SiliconFlowFreeTranslator,
        )
        target = SiliconFlowFreeTranslator.lang_map.get("ja", "")
        self.assertIn("Japanese", target)
        self.assertIn("日本語", target)
        self.assertIn("Simplified Chinese", target)

    def test_native_free_proxy_prompt_names_japanese_explicitly(self):
        from pdf2zh_next.translator.translator_impl.siliconflowfree import (
            SiliconFlowFreeTranslator,
        )
        translator = object.__new__(SiliconFlowFreeTranslator)
        translator.lang_out = SiliconFlowFreeTranslator.lang_map["ja"]
        prompts = []
        def fake_llm_translate(prompt, rate_limit_params=None):
            prompts.append(prompt)
            return "信号伝搬定数"
        translator.do_llm_translate = fake_llm_translate
        result = translator.do_translate("signal propagation constant")
        self.assertEqual(result, "信号伝搬定数")
        self.assertEqual(len(prompts), 1)
        self.assertIn("translate it into Japanese", prompts[0])
        self.assertIn("NOT Simplified Chinese", prompts[0])
        self.assertNotIn("translate it into ja,", prompts[0])

    def test_native_translator_keeps_other_language_names_unmodified(self):
        from pdf2zh_next.translator.translator_impl.siliconflowfree import (
            SiliconFlowFreeTranslator,
        )
        self.assertNotIn("fr", SiliconFlowFreeTranslator.lang_map)
