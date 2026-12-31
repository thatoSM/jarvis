"""29 December, step "river": web_lookup with no `search` opened Wikipedia's front page and came back ok."""
import unittest
from unittest import mock

from jarvis import confirm
from jarvis.browser import lookup

WORDS = "Find me the Wikipedia page about the Vaal River."


class FrontPage(unittest.TestCase):
    def searched(self, words, **given):
        confirm.begin_turn(words)
        seen = []

        def read_site(host, search, by):
            seen.append(search)
            return None, "no browser in this test"
        with mock.patch.object(lookup, "read_site", read_site):
            lookup.web_lookup(given.pop("site", "wikipedia"), **given)
        return seen[0]

    def test_the_words_of_the_request_are_searched(self):
        self.assertEqual(self.searched(WORDS), "Vaal River")
        self.assertEqual(self.searched("On Wikipedia, what does it say about Table Mountain?"), "Table Mountain")

    def test_search_words_that_are_given_stay(self):
        self.assertEqual(self.searched(WORDS, search="Orange River"), "Orange River")

    def test_the_front_page_when_that_is_asked(self):
        self.assertEqual(self.searched("What is on the front page of Wikipedia?"), "")
        self.assertEqual(self.searched("What is the latest Python version on python.org?", site="python.org"), "")


if __name__ == "__main__":
    unittest.main()
