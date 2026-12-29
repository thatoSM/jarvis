"""Real-use runs count their Google requests, and tell our limit (429) apart from Google being overloaded (503/504)."""
import unittest

from jarvis import claims
from jarvis.humantest import google_count


class Counting(unittest.TestCase):
    def test_the_two_errors_are_not_the_same(self):
        self.assertEqual(google_count.kind("429 RESOURCE_EXHAUSTED"), "our limit")
        self.assertEqual(google_count.kind("1011 You exceeded your current quota"), "our limit")
        self.assertEqual(google_count.kind("503 UNAVAILABLE. high demand"), "overloaded")
        self.assertEqual(google_count.kind("504 DEADLINE_EXCEEDED"), "overloaded")
        self.assertEqual(google_count.kind("a picture of a cat"), "")

    def test_requests_are_counted_per_model(self):
        class Models:
            def generate_content(self, model, contents):
                if contents == "full":
                    raise RuntimeError("429 RESOURCE_EXHAUSTED")
                return "ok"
        google_count.counts.clear()
        google_count._counted(Models, "generate_content")
        Models().generate_content(model="models/flash", contents="hi")
        with self.assertRaises(RuntimeError):
            Models().generate_content(model="flash", contents="full")
        one = google_count.summary("[live] turn: a\n[live] turn: b\n")
        self.assertEqual(one, {"flash": {"sent": 2, "our limit": 1}, "live turns": 2})
        self.assertEqual(google_count.add([one, one])["flash"]["sent"], 4)
        google_count.counts.clear()


class SaidOfAnUpload(unittest.TestCase):
    def test_selected_their_most_recent_upload_is_a_claim_that_needs_an_open(self):
        said = "I have navigated to the Sidemen channel's videos tab and selected their most recent upload."
        claims.done.clear()
        self.assertEqual(claims.unproven(None, said), "act")  # nothing was opened: held back


if __name__ == "__main__":
    unittest.main()
