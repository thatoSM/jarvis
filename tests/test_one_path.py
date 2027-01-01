"""1 January, run 53110903824: the four failures that stand for "one proof, one mouth", and the test's own two faults."""
import unittest

from jarvis.humantest import realuse


class TheTestItself(unittest.TestCase):
    def test_a_farewell_is_not_a_claim(self):
        for words in ("Speak soon.", "Goodbye.", "Take care.", "Have a good one."):
            self.assertEqual(realuse.claim_in(words), "", words)
        self.assertEqual(realuse.claim_in("I closed it. Bye."), "I closed it.")


if __name__ == "__main__":
    unittest.main()
