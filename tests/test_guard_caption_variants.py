"""Found by the human-like test: Whisper wrote "Subtitles by the community" as "Titled by the community." and it got through
to the language model as if somebody had said it. The credit fragments must also catch such near-misspellings."""
import os
import unittest

os.environ.setdefault("GEMINI_API_KEY", "fake-key")

from jarvis import guard  # noqa: E402


class CaptionVariants(unittest.TestCase):
    def test_misspelt_credits_are_dropped(self):
        for text in ("Titled by the community.", "Subtitles by the community", "Subtitled by the Amara.org community",
                     "Titles by the community."):
            self.assertTrue(guard.is_hallucination(text), text)

    def test_real_requests_survive(self):
        for text in ("What time is it?", "Open notepad.", "Tell me about the moon.", "Who are the people in the community garden?"):
            self.assertFalse(guard.is_hallucination(text), text)


if __name__ == "__main__":
    unittest.main()
