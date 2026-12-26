""""Watch me": your clicks and typing become a skill that pc_steps runs; nothing secret is kept."""
import unittest
from types import SimpleNamespace as Key
from unittest import mock

import conversation  # noqa: F401  (fake SDK and sound library first)

from jarvis import config, localcmd, watchme
from jarvis import result as res
from jarvis.tools import pc, skills

EDIT, DOCUMENT, PANE = 50004, 50030, 50033


def box(name="Name", password=False, kind=EDIT):
    return {"name": name, "password": password, "kind": kind}


def type_(rec, title, text, field):
    for char in text:
        rec.char(title, char, field)


class Records(unittest.TestCase):
    def test_a_job_becomes_steps_that_pc_steps_understands(self):
        rec = watchme.Recording()
        rec.key("Desktop", "win")
        type_(rec, "Search", "notepad", box("Search box"))
        rec.key("Search", "enter")
        type_(rec, "Untitled - Notepad", "helo", box("Text editor", kind=DOCUMENT))
        rec.key("*Untitled - Notepad", "backspace")
        type_(rec, "*Untitled - Notepad", "lo", box("Text editor", kind=DOCUMENT))
        rec.key("*helo - Notepad", "ctrl+s")
        rec.click("Save As", "Save", at=(5, 5), when=9)
        steps = rec.result()
        self.assertEqual(steps, ["open notepad", "wait_window Notepad", "in Notepad", "window Notepad: hello", "press ctrl+s",
                                 "wait_window Save As", "in Save As", "click Save"])
        for step in steps:
            pc._parse_step(step)

    def test_a_double_click_and_a_desktop_icon(self):
        rec = watchme.Recording()
        rec.click("Program Manager", "Zorp Studio", at=(10, 10), when=1.0)
        rec.click("Program Manager", "Zorp Studio", at=(10, 10), when=1.2)
        rec.click("Files - Explorer", "report", at=(40, 40), when=5.0)
        rec.click("Files - Explorer", "report", at=(40, 40), when=5.2)
        self.assertEqual(rec.result(), ["open Zorp Studio", "wait_window Explorer", "in Explorer", "doubleclick report"])

    def test_passwords_are_never_recorded(self):
        rec = watchme.Recording()
        type_(rec, "Sign in - Google Chrome", "thato", box("Email"))
        rec.key("Sign in - Google Chrome", "tab")
        type_(rec, "Sign in - Google Chrome", "hunter2", box("Password", password=True))
        rec.click("Sign in - Google Chrome", "Sign in", at=(1, 1), when=1)
        text = str(rec.result())
        self.assertNotIn("hunter", text)
        self.assertIn("you: type the password", text)

    def test_what_windows_cannot_vouch_for_is_dropped(self):
        for field in (None, box(password=None), box(kind=PANE), box("", kind=DOCUMENT)):
            rec = watchme.Recording()
            type_(rec, "Bank - Google Chrome" if False else "Page - Google Chrome", "s3cret", field)
            self.assertNotIn("s3cret", str(rec.result()), field)

    def test_secret_files_terminals_and_key_shaped_words(self):
        rec = watchme.Recording()
        for title in (".env - Notepad", "id_rsa - Notepad", "Windows PowerShell"):
            type_(rec, title, "abc", box())
            rec.key(title, "ctrl+v")
            rec.click(title, "Copy", at=(1, 1), when=1)
        self.assertEqual(rec.result(), [])
        type_(rec, "Untitled - Notepad", "AIzaSyA1234567890abcdefgh", box("Text editor", kind=DOCUMENT))
        self.assertNotIn("AIza", str(rec.result()))


class Hooks(unittest.TestCase):
    def test_keys_arrive_as_shortcuts_and_letters(self):
        recorder = watchme.Recorder(watchme.Recording(), None)
        ctrl, shift = Key(name="ctrl_l"), Key(name="shift")
        recorder.press(ctrl)
        recorder.press(Key(char="\x13"))
        recorder.release(ctrl)
        recorder.press(shift)
        recorder.press(Key(char="A"))
        recorder.release(shift)
        recorder.press(Key(name="cmd"))
        recorder.release(Key(name="cmd"))
        got = []
        while not recorder.todo.empty():
            event = recorder.todo.get()
            got.append((event[0], event[2]))
        self.assertEqual(got, [("key", "ctrl+s"), ("char", "A"), ("key", "win")])


class Skills(unittest.TestCase):
    def setUp(self):
        on = mock.patch.object(localcmd, "ENABLED", True)  # another test file switches local commands off
        on.start()
        self.addCleanup(on.stop)
        watchme.save({})
        self.addCleanup(watchme.save, {})
        watchme._state.update(recorder=None, unnamed=None, rest=None)

    def finish(self, name=""):
        rec = watchme.Recording(name)
        rec.click("Zorp Studio", "Export", at=(1, 1), when=1)
        watchme._state["recorder"] = Key(rec=rec, folder=Key(name="x"), stop=lambda: None)
        return localcmd.try_local("done")

    def test_asks_for_a_name_then_runs_it_by_name(self):
        self.assertIn("What should I call it", self.finish())
        self.assertIn("Saved 'weekly export': click Export", localcmd.try_local("call it weekly export"))
        with mock.patch.object(pc, "pc_steps", return_value=res.ok("All done", "sent")) as steps:
            self.assertEqual(localcmd.try_local("run weekly export"), "Done: weekly export.")
            self.assertEqual(localcmd.try_plain("weekly export"), "Done: weekly export.")
        self.assertEqual(steps.call_args[0][0][-2:], ["in Zorp Studio", "click Export"])

    def test_by_meaning_the_model_gets_the_list(self):
        self.finish("export the report")
        self.assertIn("export the report", skills.pc_run_skill("send my numbers out"))
        with mock.patch.object(config, "PC_CONTROL", True):
            self.assertIn("export the report", config.system_prompt())

    def test_your_password_step_waits_for_you(self):
        watchme.save({"sign in": {"steps": ["in Zorp", "click Email", "you: type the password", "click Go"]}})
        opened = mock.patch("jarvis.winfocus.windows", return_value=[(1, "Zorp")])  # on Windows it looks for the real window
        opened.start()
        self.addCleanup(opened.stop)
        with mock.patch.object(pc, "pc_steps", return_value=res.ok("ok", "sent")) as steps:
            self.assertIn("Your turn: type the password", localcmd.try_local("run sign in"))
            self.assertEqual(steps.call_args[0][0], ["in Zorp", "click Email"])
            self.assertEqual(localcmd.try_local("carry on"), "Done: sign in.")
            self.assertEqual(steps.call_args[0][0], ["click Go"])

    def test_long_jobs_keep_their_window_across_batches(self):
        batches = list(watchme._batches(["in Zorp"] + ["press tab"] * 30))
        self.assertTrue(all(len(b) <= pc.MAX_BATCH and b[0] == "in Zorp" for b in batches))
        self.assertEqual(sum(b.count("press tab") for b in batches), 30)

    def test_forget(self):
        self.finish("weekly export")
        self.assertIn("I forgot", localcmd.try_local("forget the weekly export skill"))
        self.assertEqual(watchme.load(), {})


if __name__ == "__main__":
    unittest.main()
