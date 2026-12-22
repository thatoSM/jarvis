"""Project check, voice typing, routines and phone: read-only, on command, fixed commands only."""
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import checkpoint, features, localcmd, phone, projects, routines, voicetyping

NAMES = ("projects", "typing", "routines", "phone")


class Extras(unittest.TestCase):
    def setUp(self):
        for name in NAMES:
            features.set_on(name, True)
            self.addCleanup(features.set_on, name, False)
        routines._file().unlink(missing_ok=True)
        self.addCleanup(voicetyping.stop)

    def say(self, words):
        return checkpoint.local(localcmd.try_local(words))

    def test_project_check_reads_only(self):
        asked = []

        def fetch(path):
            asked.append(path)
            return [{}] if "pulls" in path else {"workflow_runs": [{"conclusion": "success"}]}
        with mock.patch.dict("os.environ", {"PROJECT_REPOS": "me/app, not a repo"}):
            self.assertEqual(str(projects.check(fetch)), "app: 1 open pull request, last build success.")
        self.assertEqual(len(asked), 2)
        with mock.patch.dict("os.environ", {"PROJECT_REPOS": ""}):
            self.assertIn("PROJECT_REPOS", str(projects.check(fetch)))

    def test_typing_on_command_never_enter_never_passwords(self):
        typed = []
        with mock.patch.object(voicetyping, "send", typed.append), mock.patch.object(voicetyping.uia, "focused", lambda: {"password": False}):
            self.say("type this: Hello,\nworld")
            self.say("start voice typing")
            self.say("Lock the PC.")  # dictated, not obeyed
            self.say("stop typing")
            self.assertEqual(typed, ["Hello, world ", "Lock the PC. "])
        for box in ({"password": True}, None):
            with mock.patch.object(voicetyping, "send", typed.append), mock.patch.object(voicetyping.uia, "focused", lambda: box):
                self.assertIn("I typed nothing", self.say("type this: secret"))
        self.assertEqual(len(typed), 2)

    def test_routines(self):
        self.assertIn("2 steps", self.say("create a routine called check: what time is it, what day is it"))
        self.assertIn("It is", self.say("run check routine"))
        self.assertIn("never store passwords", self.say("create a routine called x: type my password"))
        self.say("create a routine called odd: what time is it, make me a sandwich")
        self.assertIn("stopped there", self.say("run odd routine"))
        self.assertIn("Deleted", self.say("delete the odd routine"))

    def test_phone_fixed_commands_only(self):
        sent = []
        answers = {"dumpsys battery": "  level: 81", "df /data": "Filesystem 1K-blocks Used Available Use% Mounted\n/dev/x 104857600 52428800 52428800 50% /data"}
        rows = dict(phone.info(lambda c: sent.append(c) or answers.get(c)))
        self.assertEqual((rows["Battery"], rows["Storage free"], rows["Android"]), ("81%", "50 of 100 GB", "not available"))
        self.assertEqual(sent, list(phone.READ.values()))
        phone.send_text("hi'; rm -rf / #", lambda c: sent.append(c) or "")
        self.assertEqual(sent[-1], "input text 'hi%srm%s-rf%s%s'")

    def test_off_means_nothing(self):
        for name in NAMES:
            features.set_on(name, False)
        for words in ("check my projects", "start voice typing", "run morning routine", "phone status"):
            self.assertIsNone(features.try_local(words), words)


if __name__ == "__main__":
    unittest.main()
