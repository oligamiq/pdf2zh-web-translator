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

    def test_mixed_script_translation_is_retried_before_returning(self):
        from pdf2zh_next.translator.translator_impl.siliconflowfree import SiliconFlowFreeTranslator

        class FakeResponse:
            status_code = 200
            def __init__(self, content): self.content = content
            def json(self): return {"content": self.content}
            def raise_for_status(self): pass

        class FakeClient:
            def __init__(self):
                self.content = iter(["信号とポンプの2次谐波生成", "信号とポンプの第2高調波発生"])
                self.calls = []
            def post(self, url, *, json, timeout):
                self.calls.append(json)
                return FakeResponse(next(self.content))

        t = object.__new__(SiliconFlowFreeTranslator)
        t.lang_out = SiliconFlowFreeTranslator.lang_map["ja"]
        t.enable_json_mode = False
        t.url = "https://example.invalid/free"
        t.client = FakeClient()
        result = t.do_translate("the signal and pump second harmonic generation")
        self.assertEqual(result, "信号とポンプの第2高調波発生")
        self.assertEqual(len(t.client.calls), 2)
        self.assertIn("Japanese", t.client.calls[1]["text"])
        self.assertIn("Simplified Chinese", t.client.calls[1]["text"])

    def test_persistently_chinese_output_fails_fast(self):
        from pdf2zh_next.translator.translator_impl.siliconflowfree import SiliconFlowFreeTranslator

        class FakeResponse:
            status_code = 200
            def json(self): return {"content": "二次谐波"}
            def raise_for_status(self): pass

        class FakeClient:
            def __init__(self): self.count=0
            def post(self, url, *, json, timeout):
                self.count += 1
                return FakeResponse()

        t=object.__new__(SiliconFlowFreeTranslator)
        t.lang_out=SiliconFlowFreeTranslator.lang_map["ja"]
        t.enable_json_mode=False
        t.url="https://example.invalid/free"
        t.client=FakeClient()
        with self.assertRaisesRegex(RuntimeError, "Simplified Chinese"):
            t.do_translate("second harmonic")
        self.assertLessEqual(t.client.count, 3)

    def test_original_chinese_quote_does_not_trigger_retry(self):
        from pdf2zh_next.translator.translator_impl.siliconflowfree import SiliconFlowFreeTranslator

        class FakeResponse:
            status_code=200
            def json(self): return {"content": "原語「谐波」を引用する"}
            def raise_for_status(self): pass

        class FakeClient:
            def __init__(self): self.count=0
            def post(self,url,*,json,timeout):
                self.count+=1
                return FakeResponse()

        t=object.__new__(SiliconFlowFreeTranslator)
        t.lang_out=SiliconFlowFreeTranslator.lang_map["ja"]
        t.enable_json_mode=False
        t.url="https://example.invalid/free"
        t.client=FakeClient()
        result=t.do_translate("The cited Chinese term is 谐波.")
        self.assertEqual(result, "原語「谐波」を引用する")
        self.assertEqual(t.client.count,1)

    def test_unihan_candidate_not_in_old_handwritten_set_is_retried(self):
        from pdf2zh_next.translator.translator_impl.siliconflowfree import SiliconFlowFreeTranslator

        class Response:
            status_code = 200
            def __init__(self, text): self.text=text
            def json(self): return {"content":self.text}
            def raise_for_status(self): pass

        class Client:
            def __init__(self):
                self.returns=iter(["光缆の信号", "光ファイバーの信号"])
                self.prompts=[]
            def post(self,url,*,json,timeout):
                self.prompts.append(json["text"])
                return Response(next(self.returns))

        t=object.__new__(SiliconFlowFreeTranslator)
        t.lang_out=SiliconFlowFreeTranslator.lang_map["ja"]
        t.enable_json_mode=False
        t.url="https://example.invalid/free"
        t.client=Client()
        self.assertEqual(t.do_translate("optical cable signal"),"光ファイバーの信号")
        self.assertEqual(len(t.client.prompts),2)

    def test_shared_kanji_chinese_term_uses_dictionary_for_retry_hints(self):
        from pdf2zh_next.translator.translator_impl.siliconflowfree import SiliconFlowFreeTranslator

        class Response:
            status_code=200
            def __init__(self, text): self.text=text
            def json(self): return {"content":self.text}
            def raise_for_status(self): pass

        class Client:
            def __init__(self):
                self.returns=iter(["この参数は高い", "このパラメータは高い"])
                self.prompts=[]
            def post(self,url,*,json,timeout):
                self.prompts.append(json["text"])
                return Response(next(self.returns))

        t=object.__new__(SiliconFlowFreeTranslator)
        t.lang_out=SiliconFlowFreeTranslator.lang_map["ja"]
        t.enable_json_mode=False
        t.url="https://example.invalid/free"
        t.client=Client()
        self.assertEqual(t.do_translate("this parameter is high"),"このパラメータは高い")
        self.assertIn("参数",t.client.prompts[1])
        self.assertIn("パラメータ",t.client.prompts[1])
        self.assertEqual(len(t.client.prompts),2)

    def test_json_translation_mode_preserved_when_dictionary_forces_retry(self):
        from pdf2zh_next.translator.translator_impl.siliconflowfree import SiliconFlowFreeTranslator

        class Response:
            status_code=200
            def __init__(self, text): self.text=text
            def json(self): return {"content":self.text}
            def raise_for_status(self): pass

        class Client:
            def __init__(self):
                self.returns=iter([
                    '{"id":1,"output":"測定参数"}',
                    '{"id":1,"output":"測定パラメータ"}',
                ])
                self.requests=[]
            def post(self,url,*,json,timeout):
                self.requests.append(json)
                return Response(next(self.returns))

        t=object.__new__(SiliconFlowFreeTranslator)
        t.lang_out=SiliconFlowFreeTranslator.lang_map["ja"]
        t.enable_json_mode=True
        t.url="https://example.invalid/free"
        t.client=Client()
        text='Translate: [{"id":1,"input":"parameter"}]'
        output=t.do_llm_translate(text,{"request_json_mode":True})
        self.assertIn("パラメータ",output)
        self.assertEqual(len(t.client.requests),2)
        self.assertTrue(all(r.get("requestJsonMode") is True for r in t.client.requests))

    def test_native_translator_keeps_other_language_names_unmodified(self):
        from pdf2zh_next.translator.translator_impl.siliconflowfree import (
            SiliconFlowFreeTranslator,
        )
        self.assertNotIn("fr", SiliconFlowFreeTranslator.lang_map)
