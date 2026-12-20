"""Run with:  python -m unittest discover tests
Uses a throwaway database, so your real data/jarvis.db is never touched."""
import os
import sys
import tempfile
import types
import unittest

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
# Stub the Gemini SDK so tests run without it installed or a network
for name in ("google", "google.genai", "dotenv", "ddgs"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["dotenv"].load_dotenv = lambda *a, **k: None
sys.modules["ddgs"].DDGS = object

from jarvis import config, memory  # noqa: E402
from jarvis.tools.memory_tools import recall_facts, remember_fact  # noqa: E402
from jarvis.tools.notes import add_note, list_notes, search_notes  # noqa: E402


class MemoryTests(unittest.TestCase):
    def setUp(self):
        for table in ("messages", "facts", "notes"):
            with memory.db():
                memory.db().execute(f"DELETE FROM {table}")

    def test_facts_save_overwrite_recall(self):
        remember_fact("Favourite Colour", "blue")
        remember_fact("favourite colour", "green")
        self.assertEqual(recall_facts("colour"), "favourite colour: green")
        self.assertEqual(recall_facts("nothing-like-this"), "No matching facts saved.")

    def test_facts_appear_in_system_prompt(self):
        remember_fact("favourite colour", "blue")
        self.assertIn("favourite colour: blue", config.system_prompt())

    def test_notes_add_list_search(self):
        add_note("Physics", "F = m * a")
        add_note("maths", "100% of x is x")
        self.assertIn("[physics]", list_notes("PHYS"))
        self.assertNotIn("maths", list_notes("physics"))
        self.assertIn("F = m * a", search_notes("m * a"))
        self.assertEqual(search_notes("100%").count("#"), 1)  # % matched literally
        self.assertEqual(search_notes("zzz"), "No notes found.")

    def test_history_order_and_starts_with_user(self):
        memory.save_message("model", "orphan")
        memory.save_message("user", "hi")
        memory.save_message("model", "hello")
        self.assertEqual(memory.recent_messages(), [("user", "hi"), ("model", "hello")])
        memory.clear_messages()
        self.assertEqual(memory.recent_messages(), [])

    def test_sql_injection_is_just_text(self):
        add_note("x", "a")
        search_notes("'; DROP TABLE notes; --")
        self.assertIn("[x]", list_notes())


if __name__ == "__main__":
    unittest.main()
