from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = PROJECT_ROOT / "dev" / "06-gmail-seed" / "work" / "gmail_test_data" / "insert_eml_threads.py"
FIXTURE_ROOT = PROJECT_ROOT / "data" / "synthetic" / "gmail_threads"


def load_fixture_tool():
    spec = importlib.util.spec_from_file_location("insert_eml_threads", SCRIPT_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not load Gmail fixture tool")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GmailEmlFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tool = load_fixture_tool()
        cls.scenarios = cls.tool.load_scenarios(FIXTURE_ROOT)

    def test_three_scenarios_with_four_messages_each(self) -> None:
        self.assertEqual(3, len(self.scenarios))
        self.assertEqual([4, 4, 4], [len(messages) for _, messages in self.scenarios])

    def test_every_message_is_plain_text_utf8_with_expected_recipients(self) -> None:
        for _scenario, messages in self.scenarios:
            for _path, _raw, message in messages:
                self.assertEqual("text/plain", message.get_content_type())
                self.assertEqual("utf-8", message.get_content_charset())
                self.assertIn("jes@aicompany.com", str(message["To"]))
                self.assertTrue(str(message["Cc"]).strip())
                self.assertTrue(message.get_content().strip().endswith("감사합니다."))

    def test_reply_headers_form_a_complete_chain(self) -> None:
        for _scenario, messages in self.scenarios:
            ids = [str(message["Message-ID"]) for _, _, message in messages]
            self.assertIsNone(messages[0][2].get("In-Reply-To"))
            self.assertIsNone(messages[0][2].get("References"))
            for index in range(1, 4):
                message = messages[index][2]
                self.assertEqual(ids[index - 1], str(message["In-Reply-To"]))
                self.assertEqual(ids[:index], str(message["References"]).split())


if __name__ == "__main__":
    unittest.main()
