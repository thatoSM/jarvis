"""The backup brain (Groq), your own words, your own wake model and the daily check. No network, no microphone, made-up data."""
import json
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

import numpy as np

from jarvis import brain, config, confirm, firstrun, identity, memory, selfcheck, words
from jarvis import groq_brain, wakemodel


def reply(content="", calls=None):
    return {"content": content, "tool_calls": calls}


def call(name, **arguments):
    return {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        patch = mock.patch.object(config, "DATA_DIR", self.data)
        patch.start()
        self.addCleanup(patch.stop)
        identity.reload()
        self.addCleanup(identity.reload)


class Groq(Folder):
    def setUp(self):
        super().setUp()
        for target, name, value in ((config, "GROQ_API_KEY", "gsk_made_up"), (memory, "recent_messages", lambda n: [])):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.groq = groq_brain.GroqBrain()
        confirm.begin_turn("what time is it")
        self.addCleanup(confirm.end_turn)

    def answers(self, *turns):
        self.groq._call = mock.Mock(side_effect=list(turns))

    def test_runs_the_tool_and_says_the_answer(self):
        ran = mock.Mock(return_value="It is nine o'clock.")
        self.groq.tools["get_time"] = ran
        self.answers(reply(calls=[call("get_time")]), reply("It's nine o'clock."))
        said = []
        self.assertEqual(self.groq.ask("what time is it", on_sentence=said.append), "It's nine o'clock.")
        self.assertEqual(said, ["It's nine o'clock."])
        ran.assert_called_once_with()

    def test_failure_before_any_tool_goes_to_the_next_brain(self):
        self.answers(groq_brain.GroqError("429", 429))
        with self.assertRaises(groq_brain.GroqError):
            self.groq.ask("hello")

    def test_failure_after_a_tool_never_lets_another_brain_redo_it(self):
        self.groq.tools["get_time"] = mock.Mock(return_value="It is nine o'clock.")
        self.answers(reply(calls=[call("get_time")]), groq_brain.GroqError("429", 429))
        self.assertEqual(self.groq.ask("what time is it"), "It is nine o'clock.")

    def test_done_without_a_tool_is_not_believed(self):
        self.answers(reply("Done."))
        self.assertNotEqual(self.groq.ask("open notepad"), "Done.")

    def test_429_stops_calls_until_retry_after(self):
        err = urllib.error.HTTPError("u", 429, "slow", {"retry-after": "30"}, None)
        with mock.patch("urllib.request.urlopen", side_effect=err) as sent:
            for _ in range(2):
                with self.assertRaises(groq_brain.GroqError):
                    self.groq._call([])
        self.assertEqual(sent.call_count, 1)

    def test_fits_in_the_free_tokens_a_minute(self):
        from jarvis.tools.apps import windows_search
        from jarvis.tools.pc import PC_TOOLS  # Windows has PC control on, so measure with these tools on every machine
        from jarvis.tools.skills import pc_run_skill
        from jarvis.tools.system import internet_speed, pc_setting
        every = list(dict.fromkeys([*groq_brain.ALL_TOOLS, *PC_TOOLS, windows_search, pc_setting, internet_speed, pc_run_skill]))
        with mock.patch.object(groq_brain, "ALL_TOOLS", every), mock.patch.object(config, "PC_CONTROL", True):
            groq = groq_brain.GroqBrain()
            size = len(json.dumps(groq.schemas)) + len(groq._system("what time is it"))
        self.assertLess(size, 4 * 4000)  # about 4 characters a token; the free limit is 8,000 a minute and a tool needs two calls

    def test_order_is_gemini_groq_offline_and_no_key_means_no_groq(self):
        with mock.patch.object(config, "GEMINI_API_KEY", "k"), mock.patch.object(brain, "GeminiBrain") as gemini:
            gemini.return_value.name = "gemini"
            self.assertEqual([b.name for b in brain.Brain().backends], ["gemini", "groq", "ollama"])
            with mock.patch.object(config, "GROQ_API_KEY", ""):
                self.assertEqual([b.name for b in brain.Brain().backends], ["gemini", "ollama"])
            with mock.patch.object(config, "FORCE_OFFLINE", True):
                self.assertNotIn("groq", [b.name for b in brain.Brain(prefer="ollama").backends])

    def test_first_run_saves_only_an_accepted_key(self):
        with mock.patch.object(config, "ROOT", self.data), mock.patch.dict("os.environ"):
            self.data.mkdir(exist_ok=True)
            firstrun.groq_step(firstrun.Asker(["not-a-key", "gsk_old", "gsk_good", ""]), check=lambda k: "refused" if k == "gsk_old" else "ok")
            self.assertEqual((self.data / ".env").read_text(), "GROQ_API_KEY=gsk_good\n")


class Words(Folder):
    def test_nothing_of_yours_changes_nothing(self):
        self.assertEqual(words.hotwords("Jarvis, YouTube"), "Jarvis, YouTube")
        self.assertEqual(words.prompt_line(), "")

    def test_your_list_corrections_and_often_heard_names(self):
        words.add("Zanzibar Project")
        (self.data / "learned-corrections.jsonl").write_text(json.dumps({"right": "I meant Kwame"}) + "\n")
        heard = [{"heard": "Open the Lumen folder."}] * 3 + [{"heard": "Play Rarely please"}]
        (self.data / "traces.jsonl").write_text("".join(json.dumps(h) + "\n" for h in heard))
        self.assertEqual(words.mine(), ["Zanzibar Project", "Kwame", "Lumen"])
        self.assertEqual(words.hotwords("Jarvis"), "Jarvis, Zanzibar Project, Kwame, Lumen")
        self.assertEqual(words.hotwords(""), "")  # switched off stays off
        self.assertIn("Kwame", config.system_prompt())
        self.assertNotIn("Kwame", config.system_prompt(local=True))


class Daily(Folder):
    def checks(self, **ok):
        return {name: (lambda value=value: (value, "made up")) for name, value in ok.items()}

    def test_says_one_line_only_when_something_got_worse(self):
        self.assertEqual(selfcheck.daily(self.checks(mic=True, disk=True), "2026-01-01"), "")
        self.assertEqual(selfcheck.daily(self.checks(mic=None, disk=True), "2026-01-02"), "")  # not testable is not worse
        said = selfcheck.daily(self.checks(mic=False, disk=False), "2026-01-03")
        self.assertEqual(said, "Since yesterday the microphone is silent and the disk is nearly full.")
        self.assertEqual(selfcheck.daily(self.checks(mic=False, disk=False), "2026-01-03"), "")  # once a day
        self.assertEqual(selfcheck.daily(self.checks(mic=False, disk=False), "2026-01-04"), "")  # still broken is not worse

    def test_a_check_that_crashes_is_not_tested(self):
        self.assertIsNone(selfcheck.run({"mic": mock.Mock(side_effect=OSError())})["mic"]["ok"])


class WakeFiles(Folder):
    def test_a_model_belongs_to_the_name(self):
        self.assertIsNone(wakemodel.personal())
        (self.data / "wake-model").mkdir(parents=True)
        (self.data / "wake-model" / "hey_jarvis.onnx").write_bytes(b"x")
        self.assertEqual(wakemodel.personal().stem, "hey_jarvis")
        identity.save(new_name="Nova")
        self.assertIsNone(wakemodel.personal())

    def test_the_kaggle_zip_holds_only_recordings_and_the_name(self):
        wakemodel.write_wav(wakemodel.train_dir() / "positive" / "1.wav", np.zeros(100, dtype=np.float32))
        (self.data / "traces.jsonl").write_text("private")
        with zipfile.ZipFile(wakemodel.package()) as z:
            self.assertEqual(sorted(z.namelist()), ["meta.json", "positive/1.wav"])

    def test_a_zip_for_another_name_is_refused(self):
        bad = self.data / "other.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("../hey_nova.onnx", b"x")
        with self.assertRaises(RuntimeError):
            wakemodel.install(bad)


if __name__ == "__main__":
    unittest.main()
