"""Your own name and voice for the assistant: nothing changes for "Jarvis", and nothing says "Jarvis" under another name."""
import os
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import appwindow, codewatch, config, followup, identity, persona, stopflag


class Base(unittest.TestCase):
    def setUp(self):
        self.forget()
        self.addCleanup(self.forget)

    def forget(self):
        for f in ("identity.json", "name-test.flag"):
            (config.DATA_DIR / f).unlink(missing_ok=True)
        identity.reload()


class DefaultStaysAsItWas(Base):
    def test_nothing_is_rewritten(self):
        for text in ("Jarvis: hello", "hey jarvis, stop", "Restart Jarvis", "jarvis dot log"):
            self.assertEqual(identity.show(text), text)
            self.assertEqual(identity.heard(text), text)
        self.assertFalse(identity.is_custom())
        self.assertEqual((identity.voice(), identity.offline_voice()), ("", ""))

    def test_reset_goes_back(self):
        identity.save(new_name="Athena", new_voice="Kore", offline="en_GB-alba-medium")
        identity.reset()
        self.assertEqual((identity.name(), identity.voice(), identity.offline_voice()), ("Jarvis", "", ""))


class AnotherName(Base):
    def setUp(self):
        super().setUp()
        identity.save(new_name="Athena")

    def test_it_wakes_to_the_new_name_only(self):
        self.assertTrue(followup.mentions_wake(identity.heard("Hey Athena, what time is it?")))
        self.assertEqual(followup.strip_wake(identity.heard("Hey Athena, what time is it?")), ("what time is it?", True))
        for old in ("Hey Jarvis.", "Jarvis, stop"):
            self.assertFalse(followup.mentions_wake(identity.heard(old)), old)

    def test_stop_and_goodbye_use_the_new_name(self):
        from jarvis import live, wordstop
        self.assertTrue(stopflag.is_stop_phrase(identity.heard("Athena stop")))
        self.assertTrue(wordstop.decide(identity.heard("hey Athena"), ""))
        self.assertTrue(live.is_end_phrase(identity.heard("Goodbye Athena.")))

    def test_nothing_shown_says_jarvis(self):
        self.assertEqual(identity.show("Jarvis: I am Jarvis. Say 'hey jarvis'."), "Athena: I am Athena. Say 'hey Athena'.")
        self.assertNotIn("Jarvis", config.system_prompt())
        self.assertNotIn("Jarvis", config.system_prompt(local=True))
        page = appwindow.page().split("<script>")[0]
        self.assertNotIn("Jarvis", page)
        self.assertNotIn("Jarvis", identity.show(appwindow.page().split("// ---------- name and voice")[1]))

    def test_paths_and_settings_are_left_alone(self):
        for text in ("python -m jarvis.doctor", "logs\\jarvis.log", "JARVIS_DB", "C:\\projects\\Jarvis\\run.ps1"):
            self.assertEqual(identity.show(text), text)

    def test_the_trained_model_is_not_used(self):
        from jarvis import main

        class Listener:
            class wake:
                @staticmethod
                def predict(chunk):
                    raise AssertionError("the hey jarvis model was asked")
        self.assertEqual(main._wake_score(Listener, None), 0.0)

    def test_a_change_restarts_the_running_assistant(self):
        restarted, ticks = [], []

        def tick(_seconds):
            ticks.append(1)
            if len(ticks) == 1:
                identity._write({"name": "Orion", "asked": True})
                identity._current = {"name": "Athena"}  # what the running process still believes
                os.utime(identity._file(), ns=(1, 1))
        codewatch.watch_identity(restart=lambda: restarted.append(1), idle=lambda: True, sleep=tick, stop=lambda: len(ticks) > 3)
        self.assertEqual(restarted, [1])


class Warnings(Base):
    def test_short_and_common_names_warn_and_suggest_a_longer_one(self):
        self.assertIn("very short", " ".join(identity.check("Bo")[1]))
        self.assertIn("common word", " ".join(identity.check("music")[1]))
        self.assertIn("Athena", " ".join(identity.check("Bo")[1]))
        self.assertEqual(identity.check("Calypso")[1], [])

    def test_stop_words_and_junk_cannot_be_names(self):
        for bad in ("stop", "yes", "R2D2", "", "one two three"):
            self.assertEqual(identity.check(bad)[0], "", bad)


class Voices(Base):
    def test_a_voice_brings_the_matching_offline_voice(self):
        self.assertEqual(persona.choose_voice("kore", download=lambda m: True), "")
        self.assertEqual((identity.voice(), identity.offline_voice()), ("Kore", "en_GB-alba-medium"))
        persona.choose_voice("Puck", download=lambda m: True)
        self.assertEqual(identity.offline_voice(), "en_GB-alan-medium")

    def test_a_failed_download_changes_nothing(self):
        self.assertIn("nothing changed", persona.choose_voice("Kore", download=lambda m: False))
        self.assertEqual(identity.voice(), "")

    def test_only_the_listed_voices_exist(self):
        self.assertIn("not one", persona.choose_voice("my-friend.wav", download=lambda m: True))


class FiveTimes(Base):
    def test_it_counts_wakes_and_learns_a_near_spelling(self):
        class Listener:
            tries = iter([True, True, False, True, True])

            def transcribe(self, audio):
                return "Hey Athina."

            def wait_for_wake_word(self, timeout=None):
                assert identity.name() == "Athena" and not identity.test_running_elsewhere()
                self.transcribe(None)
                return next(self.tries)
        test = persona.NameTest("Athena", parts=Listener, pause=lambda s: None)
        test.run()
        self.assertEqual((test.state["woke"], test.state["tried"], test.state["error"]), (4, 5, ""))
        self.assertEqual(test.state["aliases"], ["Athina"])
        self.assertFalse((config.DATA_DIR / "name-test.flag").exists())
        self.assertEqual(identity.name(), "Jarvis")  # trying a name saves nothing
        persona.save_name("Athena", test.state["aliases"])
        self.assertTrue(followup.mentions_wake(identity.heard("hey athina")))


class FirstStart(Base):
    def test_only_a_pc_that_never_ran_it_is_asked(self):
        empty = config.DATA_DIR / "fresh"
        empty.mkdir(exist_ok=True)
        with mock.patch.object(config, "DATA_DIR", empty):
            identity.reload()
            self.assertTrue(identity.first_start())
            (empty / "traces.jsonl").write_text("{}")
            self.assertFalse(identity.first_start())
            (empty / "traces.jsonl").unlink()


if __name__ == "__main__":
    unittest.main()
