"""2 January 15:48: you said no, "Thank you. Thank you. Thank you." was taken for a yes, and Alt+F4 closed another tab."""
import re
import threading
import unittest
from unittest import mock

import numpy as np

import conversation as conv  # noqa: F401  (fake SDK and sound library first)
from jarvis import answer, confirm, guard, main, reader, stopflag
from tests import replay

ASKED = 'Press alt+F4 in ".env - Notepad"? (it would close unsaved work)'
SOUND = np.full(16000, 0.1, dtype=np.float32)
NOTHING = np.zeros(0, dtype=np.float32)


class LostNo(unittest.TestCase):
    def setUp(self):
        self.r = replay.Replay(self)
        self.title = ".env - Notepad"
        self.answers, self.after = [], []  # what this PC makes of each recording; what is said after it
        self.judged = []

        def tape(speaker, line):
            speaker.speak(line)
            self.heard = self.answers.pop(0) if self.answers else None
            return (NOTHING if self.heard is None else SOUND), False

        def watch():
            later = self.after.pop(0) if self.after else None

            def stop():
                if later is None:
                    return NOTHING
                self.heard = later
                return SOUND
            return stop
        tape.watch = watch

        class Stt:
            def transcribe_answer(_self, audio):
                return "" if guard.is_hallucination(self.heard) else self.heard
        confirm.set_confirmer(main.voice_confirmer(None, Stt(), self.r.speaker, tape=tape))

        def judge(question, reply):
            self.judged.append(reply)
            return True  # the model of that day: it said yes to anything
        confirm.set_judge(judge)
        self.addCleanup(confirm.set_judge, None)
        self.addCleanup(setattr, confirm, "_no_at", float("-inf"))

        def act(**kwargs):
            self.r.ran.append(("pc_press", kwargs))
            return "Closed."

        def press(**kwargs):
            question = lambda **kw: f'Press alt+F4 in "{self.title}"? (it would close unsaved work)'
            return confirm.destructive(question)(act)(**kwargs)
        self.r.s.tools["pc_press"] = press
        self.r.recv(said="Close this tab.")

    def press(self):
        return self.r.calls("pc_press", keys="alt+f4")

    def test_thank_you_three_times_is_no_answer(self):
        self.assertTrue(guard.is_hallucination("Thank you. Thank you. Thank you."))
        self.assertTrue(guard.is_hallucination("Bye. Bye. Bye."))
        self.answers = ["Thank you. Thank you. Thank you."]
        self.press()
        self.assertEqual((self.r.ran, self.judged), ([], []))
        self.assertEqual(self.r.speaker.said[1:], ["I did not get that. Yes or no?"], "he asks once more")

    def test_thanks_alone_is_never_a_yes(self):
        for words in ("thanks", "thank you so much", "thank you thank you very much"):
            self.assertIsNone(confirm.meaning(ASKED, words), words)
        self.assertTrue(confirm.meaning(ASKED, "yes thank you"))

    def test_a_no_before_the_recording(self):
        self.answers = ["yes"]
        self.r.s.tools["pc_press"] = (lambda press: lambda **kw: (confirm.heard_no("No."), press(**kw))[1])(self.r.s.tools["pc_press"])
        self.assertIn("said no", self.press())
        self.assertEqual(self.r.ran, [])

    def test_a_no_inside_the_recording(self):
        self.answers = ["No."]
        confirm.set_judge(None)
        self.press()
        self.assertEqual(self.r.ran, [])

    def test_a_no_after_it_while_the_judge_thinks(self):
        self.answers, self.after = ["go on then, close that one for me"], ["No, no."]
        self.assertIn("said no", self.press())
        self.assertEqual(self.r.ran, [])

    def test_a_stop_after_it(self):
        self.answers, self.after = ["yes"], ["stop"]
        self.press()
        self.assertEqual(self.r.ran, [])

    def test_a_plain_yes_still_works(self):
        self.answers = ["yes"]
        self.press()
        self.assertEqual(len(self.r.ran), 1)

    def test_words_that_only_hold_a_no_do_not_count_as_one(self):
        confirm.heard_no("close the tab with no title")
        self.assertEqual(confirm._no_at, float("-inf"))

    def test_another_window_than_the_one_asked_about_voids_the_yes(self):
        self.answers = ["yes"]
        real = self.r.speaker.speak

        def speak(line):
            real(line)
            self.title = "Once - Notepad"  # you closed .env yourself meanwhile
        self.r.speaker.speak = speak
        self.answers = ["yes", None, None]
        self.press()
        self.assertEqual(self.r.ran, [])
        self.assertTrue(any("Once - Notepad" in line for line in self.r.speaker.said), "asked again about what is there now")

    def test_a_question_nobody_could_hear_has_no_yes(self):
        real = self.r.speaker.speak
        self.r.speaker.speak = lambda line: (real(line), confirm.unheard())
        self.answers = ["yes"]
        self.press()
        self.assertEqual(self.r.ran, [])

    def test_quote_marks_are_not_a_wrong_reading(self):
        line = ASKED + " Shall I?"
        self.assertTrue(reader.same(line, line.replace('"', "'")))


class Stream:
    def __init__(self, loud):
        self.loud, self.n = loud, 0

    def read(self, count):
        self.n += 1
        return np.full((count, 1), 0.2 if self.n in self.loud else 0.0, dtype=np.float32), False


class Vad:
    def reset(self):
        pass

    def process(self, frame):
        return 0.9 if float(np.abs(frame).max()) > 0.1 else 0.0


class Fetching:
    """The voice is still being fetched: "speaking", and no sound yet."""

    def __init__(self):
        self.cut = False

    def is_speaking(self):
        return not self.cut

    def playback_rms(self):
        return 0.0

    def interrupt(self):
        self.cut = True


class TheNoSaidBeforeTheQuestionSounds(unittest.TestCase):
    def test_it_is_recorded(self):
        speaker = Fetching()
        frames, _over = answer.record(Stream(range(20, 30)), speaker, Vad(), lambda: None)
        self.assertGreater(len(frames), 5)
        self.assertTrue(speaker.cut)

    def test_listening_on_hands_over_speech_only(self):
        for loud, expected in ((range(2, 8), True), ((), False)):
            done, stream = threading.Event(), Stream(loud)
            real = stream.read
            stream.read = lambda count: (stream.n >= 10 and done.set(), real(count))[1]
            self.assertEqual(bool(answer.until(stream, Vad(), done)), expected)


if __name__ == "__main__":
    unittest.main()
