"""Replay of the real PC log, 2026-12-22 08:39-08:41: exact words, order and timings. Real-voice results are NOT TESTED."""
import asyncio
import sys
import types as _t
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np

import test_commands  # noqa: F401  (fake SDK first)
sys.modules.setdefault("sounddevice", _t.ModuleType("sounddevice"))  # CI has no audio library
from jarvis import config, followup, live, stopflag, wake, wordstop


class Player:
    def __init__(self):
        self.written, self.cleared, self.playing = [], 0, True

    def write(self, pcm):
        self.written.append(bytes(pcm))

    def clear(self):
        self.cleared += 1
        self.written = []

    def busy(self):
        return self.playing


def content(text=None, said=None, data=None, turn_complete=False, interrupted=False):
    part = NS(inline_data=NS(data=data))
    return NS(interrupted=interrupted, turn_complete=turn_complete,
              input_transcription=NS(text=said) if said else None,
              output_transcription=NS(text=text) if text else None,
              model_turn=NS(parts=[part]) if data else None)


class Base(unittest.TestCase):
    def setUp(self):
        stopflag.clear()
        self.addCleanup(stopflag.clear)
        self.t = 100.0
        self.s = live.LiveSession(clock=lambda: self.t)
        self.c = live._Convo(lambda: self.t)
        self.p = self.s._player = Player()
        self.lines = []

    def recv(self, **kw):
        asyncio.run(self.s._on_content(content(**kw), self.p, self.c, self.lines.append))


def seconds(n):
    return b"\x10\x10" * int(live.RECV_RATE * n)


class HardQuestionStaysInLive(Base):
    def test_solve_does_not_cut_live(self):
        asked = []
        self.s.local_handler, self.s.hard_handler = lambda t: None, lambda t: asked.append(t) or "I can't see your screen."
        self.recv(said="Okay, let's solve the first question first...")
        self.recv(text="The original sheet", data=seconds(1))
        self.t += 1.0
        self.s._local_due(self.c, self.p, self.t, self.lines.append)
        self.assertEqual(asked, [], "Live keeps the question")
        self.assertEqual(self.p.cleared, 0, "the answer that started is not cut")
        self.assertFalse(self.c.drop_audio)

    def test_a_server_interrupt_does_not_cut_what_is_playing(self):
        self.recv(said="what is this")
        self.recv(text="The original sheet", data=seconds(1))
        self.recv(interrupted=True)
        self.assertEqual(self.p.cleared, 0)


class ContinueRestartsTheSentence(Base):
    def test_continue_replays_from_the_start_of_the_cut_sentence(self):
        self.recv(said="explain the sheet")
        first, second = seconds(3), b"\x20\x20" * int(live.RECV_RATE * 3)
        self.recv(text="The first part is here now. ", data=first[:-9600] + b"\0" * 9600)  # a pause between sentences
        self.recv(text="The second part is here now.", data=second)
        self.recv(turn_complete=True)
        self.t += 4.0  # one second into the second sentence you stop him
        stopflag.request_stop("you said stop", self.t)
        self.s._handle_stop(self.c, self.p, self.lines.append)
        self.t += 2.0
        self.recv(said="I'm waiting")
        self.t += 1.0
        self.s._local_due(self.c, self.p, self.t, self.lines.append)
        replay = b"".join(self.p.written)
        self.assertAlmostEqual(len(replay) / (2 * live.RECV_RATE), 3.0, delta=0.3)
        self.assertEqual(replay[-100:], second[-100:])
        self.recv(text="Sure, continuing.", data=seconds(1))  # Gemini's own reply to "I'm waiting" is dropped
        self.assertEqual(b"".join(self.p.written), replay)


class HeDoesNotStopHimself(Base):
    def test_im_jarvis_here_after_turn_complete(self):
        self.s.spoken_now = lambda: self.s.his_words(self.c) if hasattr(self.s, "his_words") else self.c.model_text
        self.recv(said="who are you")
        self.recv(text="I'm Jarvis, here and ready to help.", data=seconds(3))
        self.recv(turn_complete=True)  # Google is done sending; the voice is still playing
        self.t += 1.0
        self.assertIsNone(wordstop.decide("I'm Jarvis here", self.s.spoken_now()))
        self.p.playing = False
        self.t += 6.0  # more than 3 s after playback ended: now the words are yours
        self.assertIsNotNone(wordstop.decide("I'm Jarvis here", self.s.spoken_now()))


class WakeWords(unittest.TestCase):
    def listener(self):
        listener = wake.WakeListener.__new__(wake.WakeListener)
        listener.log = lambda *a: None
        self.t = 0.0
        listener.clock = lambda: self.t
        return listener

    def hear(self, listener, text, at, unclear=False):
        """Whisper heard `text`; when it is unsure the plain call returns "" and only .last keeps the words."""
        self.t = at

        class Stt:
            last = NS(text=text)

            def plain(self, audio):
                return "" if unclear else text
        listener.transcribe = Stt().plain
        return listener._phrase_has_wake([np.zeros(512, dtype=np.float32)])

    def test_the_morning_log(self):
        listener = self.listener()
        self.assertFalse(self.hear(listener, "Hey, James", 0.0, unclear=True))
        self.assertTrue(self.hear(listener, "Okay. Hey, Charles", 6.0, unclear=True))
        self.assertTrue(self.hear(self.listener(), "Hey Chavis", 0.0, unclear=True))
        self.assertTrue(self.hear(self.listener(), "Hey Javis", 0.0))

    def test_once_is_not_enough_and_15_seconds_is_the_limit(self):
        for text in ("Hey Travis", "Hey service"):
            self.assertFalse(self.hear(self.listener(), text, 0.0), text)
        listener = self.listener()
        self.hear(listener, "Hey James", 0.0)
        self.assertFalse(self.hear(listener, "Hey Charles", 16.0))
        self.assertFalse(followup.mentions_wake("Chavis is coming over"))


if __name__ == "__main__":
    unittest.main()
