"""Contract tests for the offline OpenAI-compatible math reflow fixture."""
import importlib.util
import json
from pathlib import Path
import unittest


def load_fixture():
    path = Path(__file__).resolve().parent / "fixtures" / "mock_openai_server.py"
    spec = importlib.util.spec_from_file_location("pdftr_math_mock_fixture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class InlineMathFixtureProtocolTests(unittest.TestCase):
    def setUp(self):
        self.fixture = load_fixture()

    def test_batch_ignores_placeholder_examples_in_instructions(self):
        rows = [
            {"id": 8, "input": "where {v1} and {v2} are symbols", "layout_label": "text"},
            {"id": 12, "input": "the image {v3} follows text", "layout_label": "text"},
        ]
        prompt = (
            "A translation prompt with examples: {v1}, <b1>, {v1}.\n"
            "## Here is the input:\n\n" + json.dumps(rows)
        )
        source, symbols, answer = self.fixture.mock_translation(
            {"messages": [{"role": "user", "content": prompt}]}
        )
        result = json.loads(answer)
        self.assertEqual([item["id"] for item in result], [8, 12])
        self.assertEqual([set(item) for item in result], [{"id", "output"}] * 2)
        self.assertEqual(result[0]["output"].count("{v1}"), 1)
        self.assertEqual(result[0]["output"].count("{v2}"), 1)
        self.assertEqual(result[1]["output"].count("{v3}"), 1)
        self.assertEqual(symbols.count("{v1}"), 1)
        self.assertNotIn("<b1>", answer)

    def test_ordinary_prompt_keeps_inline_math_once(self):
        prompt = (
            "Translate to Japanese. Placeholder examples <b3> {v2}.\n"
            "Input:\n\nwhere <b1> and <b2> are signal variables."
        )
        source, symbols, answer = self.fixture.mock_translation(
            {"messages": [{"role": "user", "content": prompt}]}
        )
        self.assertEqual(symbols, ["<b1>", "<b2>"])
        self.assertEqual(answer.count("<b1>"), 1)
        self.assertEqual(answer.count("<b2>"), 1)
        self.assertNotIn("<b3>", answer)
        self.assertNotIn("{v2}", answer)
        self.assertIn("ここで、", answer)


if __name__ == "__main__":
    unittest.main()
