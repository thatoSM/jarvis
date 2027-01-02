"""2 January 09:56: every long sentence was cut off 5 s after its first pause."""
import unittest
from types import SimpleNamespace

import replay  # fakes first
from jarvis import live


class LongSentenceWithAPause(unittest.TestCase):
    def test_the_silent_line_counts_from_when_you_really_stop(self):
        r = replay.Replay(self)
        player = SimpleNamespace(busy=lambda: False)
        vad = SimpleNamespace(process=lambda x: 1.0 if x.any() else 0.0)
        start, block, cut = r.t, 512 / live.SEND_RATE, None
        for i in range(int(25 / block)):
            at = i * block
            talking = at < 2.0 or 2.7 <= at < 12.0
            r.t = start + at
            r.s._watch_speech(r.c, vad, (b"\x10\x10" if talking else b"\x00\x00") * 512)
            if r.s._unheard(r.c, player, r.t):
                cut = at
                break
        self.assertAlmostEqual(cut, 17.6, delta=0.2)
