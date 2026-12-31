"""Quiet hours, do not disturb, calls and games: no sound, the words still shown, urgent reminders still heard."""
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import numpy as np

from jarvis import config, localcmd, quiet, result as res
from jarvis.tools import timers


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patches = [mock.patch.object(config, "DATA_DIR", Path(tmp.name)), mock.patch.object(timers, "FILE", Path(tmp.name) / "timers.json"),
                   mock.patch.object(timers, "_timers", {}), mock.patch.object(timers.threading, "Timer"),
                   mock.patch.object(localcmd, "ENABLED", True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        quiet._seen["at"] = float("-inf")
        self.addCleanup(quiet._seen.update, at=float("-inf"), why=None)


class QuietTests(Base):
    def test_times_as_whisper_writes_them(self):
        for words, want in (("23 00", "23:00"), ("23:00", "23:00"), ("11 pm", "23:00"), ("11 p.m.", "23:00"), ("2300", "23:00"),
                            ("eleven o'clock at night", "23:00"), ("11", "23:00"), ("midnight", "00:00"), ("06 30", "06:30"),
                            ("12 am", "00:00"), ("1", "01:00")):
            self.assertEqual(quiet.parse_time(words, start=True), want, words)
        self.assertEqual(quiet.parse_time("7"), "07:00")
        self.assertIsNone(quiet.parse_time("25 00"))

    def test_quiet_after_23_said_out_loud(self):
        self.assertIn("23:00 to 07:00", str(localcmd.try_local("Quiet after 23:00.")))
        day = datetime(2026, 1, 1)
        for hour, inside in ((22, False), (23, True), (3, True), (6, True), (7, False), (12, False)):
            self.assertEqual(quiet.in_hours(day.replace(hour=hour)), inside, hour)
        localcmd.try_local("quiet hours from 1 pm to 2 pm")
        self.assertTrue(quiet.in_hours(day.replace(hour=13, minute=30)))
        self.assertFalse(quiet.in_hours(day.replace(hour=14)))
        localcmd.try_local("turn off quiet hours")
        self.assertFalse(quiet.in_hours(day.replace(hour=13, minute=30)))

    def test_do_not_disturb_silences_and_comes_back(self):
        sound = np.full(10, 1000, dtype=np.int16)
        self.assertEqual(quiet.silence(sound).max(), 1000)
        localcmd.try_local("do not disturb")
        self.assertEqual((quiet.silence(sound).max(), len(quiet.silence(sound)), quiet.silence(sound).dtype), (0, 10, np.int16))
        with quiet.urgent():
            self.assertFalse(quiet.muted())
        localcmd.try_local("you can talk again")
        self.assertFalse(quiet.muted())
        localcmd.try_local("do not disturb for an hour")
        self.assertTrue(quiet.dnd_on())
        self.assertFalse(quiet.dnd_on(now=time.time() + 3601))

    def test_calls_and_games(self):
        self.assertTrue(quiet.in_call(["MSTeams_8wekyb3d8bbwe"]))
        self.assertTrue(quiet.in_call([r"C:#Program Files#Zoom#bin#Zoom.exe"]))
        self.assertFalse(quiet.in_call([r"C:#Users#me#jarvis#.venv#Scripts#python.exe", r"C:#x#nvidia broadcast.exe"]))
        with mock.patch.object(quiet, "in_call", return_value=True):
            self.assertEqual(quiet.reason(), "you are in a call")
            localcmd.try_local("auto quiet off")
            self.assertIsNone(quiet.reason())
        localcmd.try_local("auto quiet on")
        with mock.patch.object(quiet, "in_game", return_value=True):
            self.assertIsNone(quiet.reason())  # you talk to him while you play: only what he says unasked is held
            self.assertTrue(quiet.hold_unasked())

    def test_only_an_urgent_reminder_is_heard(self):
        quiet.set_dnd(True)
        heard = []
        with mock.patch.object(timers, "_notify", lambda text: heard.append((text, quiet.muted()))):
            timers.set_timer(minutes=1, label="tea")
            timers.set_timer(minutes=1, label="pills", urgent=True)
            timers.set_timer(minutes=1, label="bins")
            self.assertEqual(res.of(localcmd.try_local("mark the bins reminder urgent")).status, res.OK)
            for number in list(timers._timers):
                timers._fire(number)
        self.assertEqual([silent for _, silent in heard], [True, False, False])
        self.assertTrue(quiet.muted())

    def test_urgent_survives_a_restart(self):
        timers.set_timer(minutes=5, label="pills", urgent=True)
        timers._timers.clear()
        timers.restore()
        self.assertTrue(next(iter(timers._timers.values()))["urgent"])

    def test_the_voice_plays_nothing_but_keeps_the_subtitle(self):
        for name in ("sounddevice",):
            if name not in sys.modules:  # not installed on the Linux CI
                p = mock.patch.dict(sys.modules, {name: mock.MagicMock()})
                p.start()
                self.addCleanup(p.stop)
        from jarvis import tts
        played, shown = [], []

        class Voice:
            def synthesize(self, _):
                return [mock.Mock(audio_int16_array=np.full(100, 500, dtype=np.int16), sample_rate=16000)]
        quiet.set_dnd(True)
        with mock.patch.object(tts.sd, "play", lambda audio, rate: played.append(int(np.abs(audio).max())), create=True), \
            mock.patch.object(tts.sd, "wait", create=True):
            speaker = tts.Speaker(voice=Voice())
            speaker.on_sentence_start = lambda sentence, seconds: shown.append(sentence)
            speaker.speak("Hello there.")
            speaker.wait()
        self.assertEqual((played, shown), ([0], ["Hello there."]))


if __name__ == "__main__":
    unittest.main()
