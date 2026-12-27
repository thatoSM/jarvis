"""The user's name comes from .env: a name heard in the transcript is never adopted or stored."""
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
        self.db = mock.patch.object(memory, "_db", None)  # its own connection: an open one would go on writing somewhere else
        self.db.start()

    def tearDown(self):
        if memory._db is not None:
            memory._db.close()  # Windows cannot delete a database that is still open
        self.db.stop()
        self.patch.stop()
        self.tmp.cleanup()

    def test_default_model_is_flash(self):
        self.assertEqual(config.GEMINI_MODEL, "gemini-3.5-flash")

    def test_no_personal_default_and_the_name_from_env_is_used(self):
        self.assertIn("do not use one", config.who(""))
        self.assertIn("Always call them Sam", config.who("Sam"))

    def test_prompt_forbids_transcript_names(self):
        self.assertIn("never save it", config.SYSTEM_PROMPT)

    def test_every_brain_gets_the_same_way_of_speaking(self):
        for local in (False, True):  # one personality, online and offline; the tone is the model's to judge, there are no modes
            with mock.patch.object(memory, "all_facts", return_value=[]):
                prompt = config.system_prompt(local)
            self.assertIn("Say the outcome, not the process", prompt)
            self.assertIn("only if a tool did it", prompt)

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
