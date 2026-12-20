"""The user is always Thato: a name heard in the transcript is never adopted or stored."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis import config, memory
from jarvis.tools import memory_tools


class UserNameTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(memory, "DB_PATH", Path(self.tmp.name) / "t.db", create=True)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_default_model_is_flash(self):
        self.assertEqual(config.GEMINI_MODEL, "gemini-3.5-flash")

    def test_prompt_names_thato_and_forbids_transcript_names(self):
        self.assertIn("Thato", config.SYSTEM_PROMPT)
        self.assertIn("never save it", config.SYSTEM_PROMPT)

    def test_name_facts_are_refused(self):
        for key in ("name", "User Name", "my name"):
            self.assertTrue(memory_tools.remember_fact(key, "Travis").startswith("Not saved"))

    def test_other_facts_still_save(self):
        self.assertTrue(memory_tools.remember_fact("favourite colour", "blue").startswith("Saved"))

    def test_stored_name_fact_never_reaches_prompt(self):
        with mock.patch.object(memory, "all_facts", return_value=[("name", "Travis"), ("colour", "blue")]):
            prompt = config.system_prompt()
        self.assertNotIn("Travis", prompt)
        self.assertIn("colour: blue", prompt)


if __name__ == "__main__":
    unittest.main()
