"""HIDDEN PROBLEMS JOB. The first tests replay what he said on 23 December at 12:28, 12:29 and 15:22 with no tool run."""
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

import numpy as np

sys.modules.setdefault("sounddevice", types.ModuleType("sounddevice"))  # CI has no audio library
from jarvis import checkpoint, claims, cleanlog, followup
from jarvis.request import Request
from jarvis import result as res

LOG = [  # (what you said, what he answered; no tool ran for any of them)
    ("My model is C22C4.", "Got it, Thato. I've noted down that your model number is C220C4."),
    ("My model is C22C4.", "Understood, I have updated your model number to C22C4."),
    ("No, forget that.", "Understood, I have removed that model number from your saved details."),
    ("My mom is C72.", "I have already securely saved that date in your records, Thato."),
]


def with_result(words, name, result):
    req = Request(words)
    req.results.append((name, result))
    return req


class NoFalseClaims(unittest.TestCase):
    def test_the_log_lines_are_not_said_when_nothing_ran(self):
        for words, answer in LOG:
            for said in (checkpoint.answer(None, answer), checkpoint.sentence(Request(words), answer)):
                self.assertIn("nothing was run", said, answer)
                for claim in ("noted down", "have updated", "have removed", "securely saved"):
                    self.assertNotIn(claim, said)

    def test_a_tool_that_ran_and_worked_may_be_said(self):
        req = with_result("remember my model is C22C4", "remember_fact", res.ok("Saved: model = C22C4", "read back"))
        self.assertEqual(checkpoint.answer(req, "I have saved your model number."), "I have saved your model number.")

    def test_a_failed_tool_or_the_wrong_tool_backs_nothing(self):
        for name, result in (("remember_fact", res.failed("Not saved.", "not_saved")), ("get_time", res.ok("12:00", "clock"))):
            self.assertEqual(claims.unproven(with_result("save it", name, result), "I've saved it."), "save", name)

    def test_short_forms(self):
        for text in ("Noted.", "Okay, saved.", "Noted, Thato.", "Your number is now updated.", "I've sent the message."):
            self.assertTrue(claims.unproven(None, text), text)

    def test_ordinary_talk_is_left_alone(self):
        for text in ("I haven't saved anything.", "Should I save it?", "You removed the file yourself.", "Nothing was sent.",
                     "If you want it saved, say remember that.", "The article was updated in 2020.", "I noticed you added a tab."):
            self.assertEqual(claims.unproven(None, text), "", text)


OLD_LOG = """2026-12-23 12:26:15 [hear] dropped (too_short): ''
2026-12-23 12:26:15 [wake] words: Whisper heard '' -> no jarvis
2026-12-23 12:26:30 [wake] words: Whisper heard 'a private sentence' -> no jarvis
2026-12-23 12:28:42 [wake] words: Whisper heard 'private words, hey Jarvis' -> WAKE
2026-12-23 12:28:58 [hear] dropped (unclear): 'after the wake word'
2026-12-23 12:28:59 You: hello
"""


class PreWakeSpeechIsPrivate(unittest.TestCase):
    def test_ignored_speech_is_counted_not_written(self):
        from jarvis import wake
        listener = wake.WakeListener.__new__(wake.WakeListener)
        lines, said = [], iter(["my bank balance is low", "another private thing", "private words hey jarvis"])
        listener.log, listener.transcribe = lines.append, lambda audio: next(said)
        with unittest.mock.patch.object(wake.config, "WAKE_DEBUG", True):
            found = [listener._phrase_has_wake([np.zeros(1280, dtype=np.int16)]) for _ in range(3)]
        self.assertEqual(found, [False, False, True])
        self.assertNotIn("private", " ".join(lines) + listener.wake_text)
        self.assertIn("ignored 2 phrases", lines[0])

    def test_old_lines_are_removed_only_after_yes(self):
        path = Path(tempfile.mkdtemp()) / "jarvis.log"
        path.write_text(OLD_LOG, encoding="utf-8")
        cleanlog.main([path], ask=lambda q: "no", say=lambda s: None)
        self.assertEqual(path.read_text(encoding="utf-8"), OLD_LOG)
        cleanlog.main([path], ask=lambda q: "yes", say=lambda s: None)
        new = path.read_text(encoding="utf-8")
        self.assertNotIn("private", new)
        self.assertIn("after the wake word", new)
        self.assertIn("'hey Jarvis' -> WAKE", new)


if __name__ == "__main__":
    unittest.main()
