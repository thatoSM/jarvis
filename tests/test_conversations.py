"""Whole Live conversations of 10+ turns. The model is scripted (see conversation.py); Jarvis's handling is real."""
import unittest
from unittest import mock

import conversation as conv
from jarvis import request, screenread


class MathsOnScreen(unittest.TestCase):
    def test_eleven_turns(self):
        c = conv.Conversation(self, commands={"open notepad": "Notepad is open."})
        # he reads the screen first, as on the PC: an answer about the screen with no look is never played
        c.c.request = request.Request("What is the answer to question one on my screen?")
        c.c.request.record("pc_read_screen", {}, "Question one: the domain is minus seven to minus three.")
        c.turn("What is the answer to question one on my screen?", "Question one: the domain is minus seven to minus three.",
               echo="the domain is minus seven")
        c.turn("And the range?", "The range is minus fifteen to zero.")
        c.turn("Okay, let's solve the first question first...", "The original sheet gives f on minus four to zero.", interrupted=True)
        # a long answer that you stop one second into its second sentence
        self.assertEqual(c.p.cleared, 0)
        c.turns += 1
        first, second = conv.audio(40, 3), conv.audio(41, 3)
        c.recv(said="Explain the whole method.")
        c.settle()
        c.recv(text="First shift the graph left. ", data=first[:-9600] + bytes(9600))
        c.recv(text="Then stretch it by three.", data=second)
        c.recv(turn_complete=True)
        c.feed_back("shift the graph")
        c.t += 4.0  # one second into the second sentence
        c.stop()
        self.assertEqual(c.p.queue, [], "a stop silences him")
        c.t += 2.0
        c.recv(said="continue")
        c.settle()
        replay = b"".join(c.p.queue)
        self.assertEqual(replay[-200:], second[-200:])
        self.assertLess(len(replay), len(first) + len(second), "only from the cut sentence, not the whole answer")
        c.recv(text="Sure.", data=conv.audio(99, 1))  # Gemini's own reply to "continue"
        c.recv(turn_complete=True)
        self.assertEqual(b"".join(c.p.queue), replay, "one voice: the replay only")
        c.playing_ends()
        c.p.queue.clear()
        c.turn("I'm Jarvis, who are you?", "I'm Jarvis, here and ready to help.", echo="here and ready")
        c.turn("New topic: what is the capital of Peru?", "The capital of Peru is Lima.")
        c.turn("How long would a flight there take?", "Roughly a day with stops.", interrupted=True)
        self.assertTrue(c.turn("open notepad", "Opening Notepad for you."), "a local command is said once, in his own voice")
        self.assertEqual((c.relayed, c.local_said), (["Notepad is open."], []))
        c.turn("Thanks. What did I ask about first?", "Question one on your screen.")
        c.turn("Give me a long summary.", "We covered the domain, the range and the method.", seconds=30, echo="the range and the method")
        c.s._control(c.c, {"action": "end"}, lambda *_: None)  # the model judges the meaning and calls the tool
        c.turn("That's all.", "Goodbye.")
        self.assertGreaterEqual(c.turns, 10)
        self.assertTrue(c.c.ending)


class StoppedBeforeTheAnswerFinished(unittest.TestCase):
    def test_ten_turns_with_an_early_stop(self):
        c = conv.Conversation(self)
        for n in range(4):
            c.turn(f"Tell me fact number {n}.", f"Fact {n} is about planet {n}.")
        c.recv(said="Read me the whole question.")
        c.settle()
        c.recv(text="The question says. ", data=conv.audio(50, 2)[:-9600] + bytes(9600))
        c.recv(text="Find the domain of g.", data=conv.audio(51, 2))
        c.t += 3.0
        c.stop()
        c.t += 1.0
        c.recv(said="I'm waiting")
        c.settle()
        replay = b"".join(c.p.queue)
        self.assertTrue(replay)
        c.recv(turn_complete=True)  # the old answer ends
        c.recv(text="Okay.", data=conv.audio(52, 1))
        c.recv(turn_complete=True)  # Gemini's reply to "I'm waiting" ends
        self.assertEqual(b"".join(c.p.queue), replay)
        c.playing_ends()
        c.p.queue.clear()
        c.turns += 1
        for n in range(5):
            self.assertTrue(c.turn(f"Now question {n}?", f"Answer {n} coming up."), "the next turns still have his voice")
        self.assertGreaterEqual(c.turns, 10)


class TypedAndWhisperPath(unittest.TestCase):
    def test_a_screen_question_has_one_brain(self):
        brain = mock.Mock()
        brain.ask.return_value = "asked the brain"
        for streamed, expected in (("read from the screen", 0), (None, 1)):
            brain.ask.reset_mock()
            with mock.patch.object(screenread, "can_stream", return_value=True), \
                    mock.patch.object(screenread, "stream_answer", return_value=streamed):
                said = screenread.answer(brain, "what is the answer to question one on my screen", lambda s: None)
            self.assertEqual(brain.ask.call_count, expected)
            self.assertEqual(said, streamed or "asked the brain")


if __name__ == "__main__":
    unittest.main()
