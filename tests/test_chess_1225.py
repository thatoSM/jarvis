"""25 December, 08:24-08:26. The game is the real one from the log: the coach read an old board and called bxc3 illegal.
The other sentences are the rules asked for that day: a short answer, and a new move cuts off the old one."""
import asyncio
import shutil
import unittest
from unittest import mock

import numpy as np

import test_commands  # noqa: F401  (installs the offline fakes)

from spar_title import spar_title
from jarvis import chesscoach, features, live, names, sight, talkover

STOCKFISH = shutil.which("stockfish") or shutil.which("/usr/games/stockfish")
TITLE = "Opening repertoire drill - Google Chrome"
OLD = "1. d4 Nf6 2. c4 g6 3. Nc3 d5 4. cxd5 Nxd5"
NOW = OLD + " 5. e4 Nxc3"


def spar(moves):
    return spar_title(moves)


@unittest.skipUnless(STOCKFISH, "no Stockfish here")
class Coach(unittest.TestCase):
    def setUp(self):
        features.set_on("chess", True)
        self.addCleanup(features.set_on, "chess", False)
        self.addCleanup(chesscoach._forget)
        self.addCleanup(names.forget_question)
        self.old, self.new, self.reads = OLD, NOW, []

        def page(fresh=False):
            self.reads.append(fresh)
            return spar(self.new if fresh else self.old), ""
        for patch in (mock.patch.object(chesscoach, "engine_path", lambda: STOCKFISH), mock.patch.object(sight, "foreground_title", lambda: TITLE),
                      mock.patch.object(chesscoach, "page", page), mock.patch.object(chesscoach, "REREADS", (0.0, 0.0))):
            patch.start()
            self.addCleanup(patch.stop)

    def say(self, words):
        return chesscoach.try_local(words.lower().rstrip(".?"), words).say


class StaleBoard(Coach):
    def test_bxc3_is_accepted_after_reading_again(self):
        said = self.say("bxc3")
        self.assertEqual(chesscoach._last["mine"][0].uci(), "b2c3", said)
        self.assertTrue(said.startswith(("Best.", "Great.")), said)
        self.assertIn(True, self.reads)

    def test_a_board_that_stays_old_is_never_called_illegal(self):
        self.new = OLD
        said = self.say("bxc3")
        self.assertEqual(said, "I can't see the latest board.")
        self.assertEqual(self.reads.count(True), 2)

    def test_a_why_about_a_move_that_does_not_fit_says_the_same(self):
        self.old = self.new = NOW
        self.say("bxc3")
        self.assertEqual(self.say("why not knight to c3"), "I can't see the latest board.")


class Short(Coach):
    def test_the_word_the_better_move_and_one_short_reason(self):
        self.old = NOW
        for move in ("bxc3", "queen to d3", "bishop to d2", "knight to f3", "pawn to a3", "queen to b3", "bishop to h6", "king to d2"):
            said = self.say(f"my move is {move}")
            word, _, rest = said.partition(". ")
            self.assertLessEqual(len(word.split()), 2, said)
            self.assertTrue(rest, said)  # never a bare "Mistake."
            self.assertLessEqual(len(said.split()), 20, said)
            if word not in ("Best", "Good", "Great", "Brilliant"):
                self.assertIn("Better is ", said)
            self.assertNotIn("Best is", said)

    def test_why_still_explains(self):
        self.old = NOW
        self.say("my move is queen to d3")
        self.assertGreater(len(self.say("why").split()), 8)

    def test_nothing_is_added_later(self):
        heard = []
        real = chesscoach.analyse
        self.old = NOW
        with mock.patch.object(chesscoach, "analyse", lambda b, s=None, stop=None: (real(b, s, stop)[0], False)), \
                mock.patch.object(chesscoach, "notify", heard.append):
            said = self.say("bxc3")
        self.assertNotIn("still checking", said)
        self.assertEqual(heard, [])


class OverHisVoice(Coach):
    def test_only_a_new_move_of_yours_counts(self):
        self.old = NOW
        saying = "best it takes back the knight"
        self.assertIsNotNone(chesscoach.overheard("bxc3", saying))
        self.assertIsNotNone(chesscoach.overheard("my move is b takes c3", saying))
        for text in ("why", "it takes back the knight", "what time is it", ""):
            self.assertIsNone(chesscoach.overheard(text, saying), text)
        self.assertIsNone(chesscoach.overheard("it attacks the knight on c6", "it attacks the knight on c6"))

    def test_a_sentence_is_cut_out_of_the_muted_sound(self):
        class Vad:
            def process(self, x):
                return float(np.abs(x).max() > 0.1)
        got = []
        talk = talkover.TalkOver(Vad(), got.append)
        loud, quiet = (np.full(2048, v, np.int16).tobytes() for v in (20000, 0))
        for block in (quiet, loud, loud, loud, quiet, quiet, quiet, quiet):
            talk.feed(block, True)
        self.assertEqual(len(got), 1)
        talk.feed(loud, False)  # not muted: the Live line has it
        self.assertEqual(len(got), 1)


class Cut(unittest.TestCase):
    def test_a_new_move_drops_what_he_is_saying_and_what_waits(self):
        async def run():
            talking = live.LiveSession.__new__(live.LiveSession)
            talking._coach_lines, talking.captions, talking._last_audio_end = set(), None, 5.0
            tasks = [asyncio.create_task(asyncio.sleep(30)) for _ in range(2)]
            talking._coach_lines.update(tasks)
            player = mock.Mock()
            talking._cut_coach(player, lambda _line: None)
            await asyncio.gather(*tasks, return_exceptions=True)
            player.clear.assert_called_once()
            self.assertTrue(all(t.cancelled() for t in tasks))
            self.assertEqual(talking._last_audio_end, 0.0)
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
