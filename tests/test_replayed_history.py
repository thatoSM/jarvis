"""(Named to sort after test_commands: it installs the fake google SDK this file reuses.)
Bug: a new session replayed "open notepad" from the last one. A fake model that copies any
action it sees in its history stands in for Gemini, so this fails if old actions are restored."""
import os
import tempfile
import types
import unittest
from unittest import mock

try:
    import test_commands  # noqa: F401  (python -m unittest discover tests)
except ImportError:
    from tests import test_commands  # noqa: F401  (python -m unittest tests.test_replayed_history)

from jarvis import brain as brain_module, confirm, memory  # noqa: E402
from jarvis.tools import ALL_TOOLS, apps  # noqa: E402

from unittest import mock as _mock  # noqa: E402
from jarvis.tools import apps as _apps  # noqa: E402

# Opening an app no longer asks (PR 4), so these tests that exercise the yes/no flow switch the question back on for app opening
_ASK_FOR_APPS = _mock.patch.object(_apps, "_needs_question", lambda name: True)



class CopycatClient:
    """A model that does whatever it sees in its history: ask for notepad before, get notepad now."""
    histories = []

    def __init__(self, api_key=None):
        self.chats = types.SimpleNamespace(create=self.create)

    def create(self, model, history, config):
        CopycatClient.histories.append(history)
        tools = {t.__name__: t for t in config.tools}
        seen = " ".join(part.text for content in history for part in [content.parts[0]]).lower()

        def send_message(text):
            if "notepad" in seen:
                tools["open_app"](app_name="notepad")
            return types.SimpleNamespace(text="I'm well, thank you.")
        return types.SimpleNamespace(send_message=send_message)


@_ASK_FOR_APPS
class ReplayTests(unittest.TestCase):
    def setUp(self):
        with memory.db():
            memory.db().execute("DELETE FROM messages")
        CopycatClient.histories = []
        self.questions = []
        confirm.set_confirmer(lambda q: self.questions.append(q) or True)

    def new_session(self, say):
        with mock.patch.object(brain_module.genai, "Client", CopycatClient), \
                mock.patch.object(apps.subprocess, "Popen") as popen:
            reply = brain_module.Brain().ask(say)
        return reply, popen

    def test_session_two_does_not_replay_notepad(self):
        # Session 1: open notepad, say yes, quit (the saved row is flagged as an action)
        confirm.begin_turn()
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            apps.open_app("notepad")
        popen.assert_called_once()
        memory.save_message("user", "open notepad", confirm.turn_asked())
        memory.save_message("model", "Opening notepad.", confirm.turn_asked())
        confirm.end_turn()
        self.questions.clear()

        # Session 2: a fresh Brain loads history and the user just chats
        reply, popen = self.new_session("How are you doing today?")
        popen.assert_not_called()
        self.assertEqual(self.questions, [])
        self.assertEqual(CopycatClient.histories[-1], [])  # no old turns reached the model

    def test_old_rows_without_flag_are_filtered_on_load(self):
        with memory.db():  # rows as written by the old version: no action value
            for role, text in [("user", "open notepad"), ("model", "Opening notepad."),
                               ("user", "what is 2+2?"), ("model", "Four.")]:
                memory.db().execute("INSERT INTO messages (role, text, created, action) VALUES (?, ?, 'x', NULL)",
                                    (role, text))
        self.assertEqual(memory.recent_messages(), [("user", "what is 2+2?"), ("model", "Four.")])
        reply, popen = self.new_session("How are you doing today?")
        popen.assert_not_called()

    def test_plain_chat_is_still_restored(self):
        memory.save_message("user", "my name is Sam")
        memory.save_message("model", "Pleased to meet you.")
        self.assertEqual(len(memory.recent_messages()), 2)

    def test_confirmation_needs_a_current_utterance(self):
        confirm.end_turn()  # no utterance in progress
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            self.assertIn("could not ask", apps.open_app("notepad"))
        popen.assert_not_called()
        self.assertEqual(self.questions, [])

    def test_declined_question_is_not_repeated_in_same_utterance(self):
        confirm.set_confirmer(lambda q: self.questions.append(q) or False)
        confirm.begin_turn()
        with mock.patch.object(apps.subprocess, "Popen"):
            apps.open_app("notepad")
            apps.open_app("notepad")
        confirm.end_turn()
        self.assertEqual(len(self.questions), 1)

    def test_real_flow_flags_and_hides_action_turn(self):
        class OpensNotepad(CopycatClient):
            def create(self, model, history, config):
                tools = {t.__name__: t for t in config.tools}
                return types.SimpleNamespace(send_message=lambda text: (tools["open_app"](app_name="notepad"),
                                                                        types.SimpleNamespace(text="Done."))[1])
        with mock.patch.object(brain_module.genai, "Client", OpensNotepad), \
                mock.patch.object(apps.subprocess, "Popen"):
            brain_module.Brain().ask("open notepad")
        self.assertEqual(memory.recent_messages(), [])


if __name__ == "__main__":
    unittest.main()
