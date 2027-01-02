"""2 January 20:03: the microphone heard the question, "I am not." and "I didn't..." became your "no", and your "Yes. Yes."
in the next recording was only searched for a "no"."""
import unittest
from unittest import mock

import numpy as np

from jarvis import confirm, echo, main
from tests import replay

SOUND, NOTHING = np.ones(16000, dtype=np.float32), np.zeros(0, dtype=np.float32)
QUESTION = "I am not sure that was meant for me. It would use open app. Shall I?"
AGAIN = "I did not get that. Yes or no?"


class HisOwnVoice(unittest.TestCase):
    def setUp(self):
        self.r = replay.Replay(self)
        self.heard_by_mic, self.after, self.over = [], [], False
        self.said = []

        def tape(speaker, line):
            self.said.append(line)
            speaker.speak(line)
            self.heard = self.heard_by_mic.pop(0) if self.heard_by_mic else None
            return (NOTHING if self.heard is None else SOUND), self.over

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
                return self.heard
        confirm.set_confirmer(main.voice_confirmer(None, Stt(), self.r.speaker, tape=tape))
        confirm.set_judge(lambda question, reply: "not" not in reply.lower() and "didn" not in reply.lower())
        self.r.recv(said="Open Paint.")

    def ask(self, question="I am not sure that was meant for me. It would use open app."):
        with confirm.current().tool():
            return confirm.permission(question)

    def test_his_own_words_are_never_your_no_and_your_yes_afterwards_counts(self):
        self.heard_by_mic, self.after = ["I am not."], ["Yes. Yes."]
        self.assertIsNone(self.ask())

    def test_headphones_by_name_are_not_trusted(self):
        with mock.patch.object(echo.config, "HEADSET", "1"):
            self.over = True
            self.heard_by_mic = ["I am not sure that was", "Yes."]
            self.assertIsNone(self.ask())
            self.assertFalse(echo.headphones(), "the microphone heard him")
        self.assertEqual(self.said[1], self.said[0], "you never heard the question: it is asked again")

    def test_a_close_spelling_of_his_words_is_no_answer_either(self):
        self.heard_by_mic = [None, "I didn't..."]
        refused = self.ask()
        self.assertNotIn("user said no", str(refused).lower().replace("did not say no", ""))
        self.assertIn("did not say no", str(refused))

    def test_a_real_no_still_wins(self):
        self.heard_by_mic, self.after = ["I am not. No."], ["Yes."]
        self.assertIn("said no", str(self.ask()))

    def test_a_no_afterwards_beats_a_yes_afterwards(self):
        self.heard_by_mic, self.after = ["I am not."], ["Yes. No."]
        self.assertIn("said no", str(self.ask()))

    def test_his_yes_or_no_echo_is_not_a_yes(self):
        self.over = True
        self.heard_by_mic = ["I am not.", "I did not get that. Yes, or no?"]
        self.assertIsNotNone(self.ask())

    def test_own_words_only(self):
        for heard in ("I am not.", "I didn't...", "not sure that was meant", "Shall I?", "Yes or no?"):
            self.assertEqual(confirm.without_own(heard, [QUESTION, AGAIN]), "", heard)
        for heard in ("Yes.", "No.", "Yes, yes.", "Do it.", "Yes, go ahead please.", "I didn't ask for that.", "Don't."):
            self.assertEqual(confirm.without_own(heard, [QUESTION, AGAIN]), heard, heard)


if __name__ == "__main__":
    unittest.main()
