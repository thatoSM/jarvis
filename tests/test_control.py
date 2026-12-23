"""Control commands: read, change, read back, undo; risky ones ask; a change that did not happen is never "done"."""
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import checkpoint, config, confirm, control, features, localcmd, winapi


class Fake:
    def __init__(self):
        self.values = {"volume": 40, "mute": False, "dark": False, "brightness": 80, "mode": (1920, 1080, 60), "wifi": True}
        self.opened, self.stuck = [], False

    def __getattr__(self, name):
        kind, _, what = name.partition("_")
        if kind == "get":
            return lambda *a: self.values.get(a[0] if what == "radio" else what)
        if kind == "set":
            def write(*a):
                if not self.stuck:
                    self.values[a[0] if what == "radio" else what] = a[-1]
            return write
        raise AttributeError(name)

    def modes(self):
        return {(1920, 1080, 60), (1920, 1080, 144)}

    def open_uri(self, uri):
        self.opened.append(uri)


class Control(unittest.TestCase):
    def setUp(self):
        self.pc, self.asked, self.answer = Fake(), [], True
        features.set_on("control", True)
        before = confirm._confirmer
        confirm.set_confirmer(lambda q: self.asked.append(q) or self.answer)
        confirm.begin_turn("")
        control._undo.clear()
        patch = mock.patch.object(control, "windows", lambda: self.pc)
        patch.start()
        for undo in (patch.stop, lambda: confirm.set_confirmer(before), lambda: features.set_on("control", False), control.keep):
            self.addCleanup(undo)
        self.addCleanup(control._undo.clear)  # "keep it" leaves a screen mode to undo, which a later test file would find

    def say(self, words):
        confirm.begin_turn(words)
        reply = localcmd.try_local(words)
        return reply, checkpoint.local(reply)

    def test_change_read_back_and_undo(self):
        reply, said = self.say("volume 30 percent")
        self.assertEqual((reply.status, self.pc.values["volume"]), ("ok", 30))
        self.assertIn("it was 40%", said)
        self.say("undo that")
        self.assertEqual(self.pc.values["volume"], 40)
        self.say("turn on dark mode")
        self.assertTrue(self.pc.values["dark"])

    def test_never_done_when_nothing_changed(self):
        self.pc.stuck = True
        reply, said = self.say("brightness 20")
        self.assertEqual(reply.status, "failed")
        self.assertIn("80%", said)

    def test_risky_things_ask_and_no_means_no(self):
        self.answer = False
        for words, key, value in (("mute", "mute", False), ("turn off wi-fi", "wifi", True), ("set the refresh rate to 144", "mode", (1920, 1080, 60))):
            reply, _ = self.say(words)
            self.assertEqual((reply.status, self.pc.values[key]), ("refused", value), words)
        self.assertEqual(len(self.asked), 3)

    def test_screen_mode_goes_back_unless_kept(self):
        with mock.patch.object(control, "KEEP_SECONDS", 0.05):
            self.say("set the refresh rate to 144")
            control._revert["timer"].join(1)
        self.assertEqual(self.pc.values["mode"], (1920, 1080, 60))
        self.say("set the refresh rate to 144")
        self.assertEqual(self.say("keep it")[1], "Kept.")

    def test_no_safe_method_opens_the_page_and_hands_the_job_on(self):
        self.assertIsNone(features.try_local("turn on night light", "turn on night light"))  # not "done": the model flips it
        self.assertEqual(self.pc.opened, ["ms-settings:nightlight"])
        self.assertIsNone(features.try_local("fans to 70 percent", "fans to 70 percent"))

    def test_off_means_nothing(self):
        features.set_on("control", False)
        for words in ("undo that", "brightness 20", "lock the pc"):
            self.assertIsNone(features.try_local(words), words)

    def test_off_windows_reads_are_unknown(self):
        if not winapi.WINDOWS:
            self.assertEqual((winapi.get_volume(), winapi.get_brightness(), winapi.get_mode()), (None, None, None))


if __name__ == "__main__":
    unittest.main()
