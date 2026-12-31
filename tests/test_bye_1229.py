"""29 December, three times: "All right, that's it for now." was answered twice with the same words."""
import unittest

import conversation as conv


class OneGoodbye(unittest.TestCase):
    def test_the_second_answer_is_not_said(self):
        c = conv.Conversation(self)
        said = "All right, that's it for now. You can go off."
        c.recv(said=said)
        c.settle()
        c.s._control(c.c, {"action": "end"}, lambda *_: None)
        c.recv(text="Understood. I am standing by.", data=conv.audio(1, 1))
        c.recv(turn_complete=True)
        once = len(c.p.queue)
        self.assertTrue(once)
        c.c.ending = False  # the side check said "not a goodbye" (15:55:30)
        c.recv(text="Understood. I am standing by.", data=conv.audio(2, 1))
        c.recv(turn_complete=True)
        self.assertEqual(len(c.p.queue), once)

    def test_your_next_words_are_answered(self):
        c = conv.Conversation(self)
        c.recv(said="Awesome.")
        c.settle()
        c.s._control(c.c, {"action": "end"}, lambda *_: None)
        c.recv(text="Glad you like it.", data=conv.audio(1, 1))
        c.recv(turn_complete=True)
        once = len(c.p.queue)
        c.playing_ends()
        self.assertTrue(c.turn("Why did you stop?", "Because you said goodbye."))
        self.assertGreater(len(c.p.queue), 0)
        self.assertTrue(once)


if __name__ == "__main__":
    unittest.main()
