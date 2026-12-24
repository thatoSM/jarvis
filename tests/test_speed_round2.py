"""Speed round 2: the moments from the log of 24 December, replayed with a scripted model. Words and titles are invented."""
import asyncio
import threading
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import replay  # fakes first
from jarvis import config, intent, live, turnlog
from jarvis import result as res
from jarvis.tools import apps, pc

CLIP = b"\x07\x07" * 2400


def patch(test, obj, name, value):
    p = mock.patch.object(obj, name, value)
    p.start()
    test.addCleanup(p.stop)


class Ack(unittest.TestCase):
    def test_on_it_plays_as_a_slow_tool_is_called(self):
        r = replay.Replay(self)
        r.s.ack_clip = CLIP
        r.fake("pc_read_screen", "A desktop.")
        r.recv(said="Check what is on my screen")
        r.t += 1.1
        r.calls("pc_read_screen")
        self.assertEqual(r.p.queue[0], CLIP)
        self.assertAlmostEqual(r.s._turn["first"] - r.s._turn["words"], 1.1)
        self.assertEqual(r.s._turn["trips"], 1)
        r.calls("pc_read_screen")
        self.assertEqual(r.p.queue.count(CLIP), 1, "once per request")

    def test_no_ack_without_a_pc_tool_or_after_he_spoke(self):
        r = replay.Replay(self)
        r.s.ack_clip = CLIP
        r.fake("get_time", "09:00")
        r.recv(said="What is the time")
        r.calls("get_time")
        self.assertNotIn(CLIP, r.p.queue)
        r = replay.Replay(self)
        r.s.ack_clip = CLIP
        r.fake("open_app", "Opened.")
        r.recv(said="Open Notepad")
        r.recv(text="On it.", data=b"\1\1" * 100)
        r.calls("open_app", app_name="notepad")
        self.assertNotIn(CLIP, r.p.queue)


    def test_his_own_on_it_that_was_waiting_is_not_said_twice(self):
        r = replay.Replay(self)
        r.s.ack_clip = CLIP
        r.fake("open_app", "Opened.")
        r.recv(said="Open Notepad and write milk")
        r.c.last_voice_at = r.t
        r.recv(text="On it.", data=b"\1\1" * 100)
        r.calls("open_app", app_name="notepad")
        self.assertEqual(r.p.queue, [], "opening an app is quick: no On it, not even his own")


class Pause(unittest.TestCase):
    def speak(self, r, seconds_quiet):
        r.recv(said="Tell me about the")
        r.c.last_voice_at = r.t
        r.t += seconds_quiet
        r.recv(text="The what?", data=b"\2\2" * 100)

    def test_a_one_second_pause_does_not_cut_you_off(self):
        r = replay.Replay(self)
        self.speak(r, 0.8)  # Google closed your turn after 0.4 s and is answering already
        self.assertEqual(r.p.queue, [], "his answer waits")
        r.t += 0.2
        r.c.last_voice_at = r.t  # you carry on after 1 second
        r.recv(said=" history of the telescope")
        r.recv(turn_complete=True)
        r.t += 3
        r.s._flush_waiting(r.c, r.p, r.lines.append)
        self.assertEqual(r.p.queue, [], "the answer to half a sentence is never played")
        self.assertIn("had not finished", " ".join(r.lines))

    def test_when_you_really_finished_it_plays(self):
        r = replay.Replay(self)
        self.speak(r, 0.8)
        r.t += 0.4
        r.s._flush_waiting(r.c, r.p, r.lines.append)
        self.assertEqual(r.p.queue, [b"\2\2" * 100])

    def test_a_noisy_room_holds_it_two_seconds_at_most(self):
        r = replay.Replay(self)
        self.speak(r, 0.1)
        r.t += live.PAUSE_HOLD_MAX
        r.c.last_voice_at = r.t
        r.s._flush_waiting(r.c, r.p, r.lines.append)
        self.assertEqual(len(r.p.queue), 1)


class Types:
    """Records what each SDK type is built with (the tests run on a fake SDK)."""

    MediaResolution = NS(MEDIA_RESOLUTION_LOW="low")

    def __getattr__(self, name):
        return lambda *a, **kw: NS(kind=name, **kw)


class Setup(unittest.TestCase):
    def test_end_of_speech_and_thinking_settings(self):
        types = Types()
        detect = live.live_config(types, tools=[]).realtime_input_config.automatic_activity_detection
        self.assertEqual((detect.silence_duration_ms, detect.end_of_speech_sensitivity), (400, "END_SENSITIVITY_HIGH"))
        self.assertEqual(live.thinking_setting(types, "gemini-4-live").thinking_level, "MINIMAL")
        self.assertEqual(live.thinking_setting(types, "gemini-2.5-flash-native-audio").thinking_budget, 0)
        patch(self, config, "LIVE_SILENCE_MS", 0)
        patch(self, config, "LIVE_END_SENSITIVITY", "")
        self.assertFalse(hasattr(live.live_config(types, tools=[]).realtime_input_config, "automatic_activity_detection"))

    def test_a_model_that_refuses_thinking_still_connects(self):
        tried, said = [], []

        def connect(model, config):
            class CM:
                async def __aenter__(self):
                    tried.append(getattr(config, "thinking_config", None))
                    if tried[-1] is not None:
                        raise ValueError("invalid argument: thinking_config")
                    return "session"
            return CM()
        s = live.LiveSession(connect=connect, models=["gemini-4-live"])
        s._types = Types
        _cm, session = asyncio.run(s._open(lambda lang: NS(), said.append))
        self.assertEqual((session, len(tried), tried[-1]), ("session", 2, None))
        self.assertIn("[live] thinking: not set", said)


class LocalSpeed(unittest.TestCase):
    def test_open_does_not_wait_for_a_slow_second_hearing(self):
        patch(self, config, "LOCAL_EARS_WAIT", 0.05)
        r = replay.Replay(self, commands={"open notepad": "Notepad is open."})
        release = threading.Event()
        self.addCleanup(release.set)

        def slow(audio):
            release.wait(1.0)
            return "open notepad"
        r.s.local_matcher = lambda text: text.lower().startswith("open notepad")
        r.s.transcribe = slow
        r.s._recent.append(bytes(3200))

        async def go():
            content = NS(interrupted=False, turn_complete=False, input_transcription=NS(text="Open Notepad."),
                         output_transcription=None, model_turn=None)
            await r.s._on_content(content, r.p, r.c, r.lines.append)
            r.t += 1.0
            began = time.monotonic()
            r.s._local_due(r.c, r.p, r.t, r.lines.append)
            while "done locally" not in " ".join(r.lines) and time.monotonic() - began < 2:
                await asyncio.sleep(0.01)
            took = time.monotonic() - began
            release.set()
            return took
        self.assertLess(asyncio.run(go()), 0.6)
        self.assertIn("not waiting for the second hearing", " ".join(r.lines))

    def test_only_harmless_commands_skip_the_wait(self):
        for words in ("Open Notepad", "can you switch to YouTube", "what's the time"):
            self.assertTrue(intent.harmless(words), words)
        for words in ("close the tab", "delete the note", "open Notepad and delete everything", "send it"):
            self.assertFalse(intent.harmless(words), words)


class ReadAhead(unittest.TestCase):
    def setUp(self):
        from jarvis import gamemode, pcmcp, sight
        self.calls = []

        def call(name, args, timeout=None):
            self.calls.append(name)
            return 'window "Notes"\n(1, 2) button "Save" [action: click]'
        patch(self, pcmcp, "client", lambda: NS(call=call))
        patch(self, pcmcp, "running", lambda: True)
        patch(self, gamemode, "why", lambda: None)
        patch(self, sight, "foreground_title", lambda: "Notes")
        patch(self, sight, "wants_screenshot", lambda: False)
        pc._pre = None
        self.addCleanup(setattr, pc, "_pre", None)

    def test_the_first_look_comes_from_the_read_ahead(self):
        self.assertTrue(pc.preread())
        self.assertIn("Save", pc._read_screen(False, 7000, ahead=True))
        self.assertEqual(self.calls, ["Snapshot"])

    def test_old_or_overtaken_reads_are_thrown_away(self):
        pc.preread()
        pc._pre["thread"].join()
        pc._pre["at"] -= config.PC_FRESH_SECONDS + 1
        pc._read_screen(False, 7000, ahead=True)
        self.assertEqual(len(self.calls), 2)
        pc.preread()
        pc._pre["thread"].join()
        pc._actions_sent += 1
        pc._read_screen(False, 7000, ahead=True)
        self.assertEqual(len(self.calls), 4)


class Batch(unittest.TestCase):
    def test_open_wait_type_is_one_round_trip(self):
        ran = []
        patch(self, apps, "open_app", lambda name: ran.append(("open", name)) or res.ok("Opened.", "t"))
        patch(self, pc, "_do_wait_for", lambda *a: ran.append(("wait", a[1])) or res.ok("there", "t"))
        patch(self, pc, "_front_window_refusal", lambda w, t: None)
        patch(self, pc, "_window_type_reason", lambda w, t: None)
        patch(self, pc, "pc_type_window", lambda w, t: ran.append(("type", w, t)) or res.ok("typed", "t"))
        patch(self, pc, "_finish", lambda label, result, **kw: result)
        out = pc.pc_steps("open notepad, wait_window Notepad, window Notepad: milk, bread")
        self.assertFalse(res.bad(out), str(out))
        self.assertEqual(ran, [("open", "notepad"), ("wait", "Notepad"), ("type", "Notepad", "milk, bread")])

    def test_a_failed_open_stops_the_rest(self):
        ran = []
        patch(self, apps, "open_app", lambda name: res.failed("No app.", "no_app"))
        patch(self, pc, "pc_type_window", lambda w, t: ran.append(t))
        patch(self, pc, "_finish", lambda label, result, **kw: result)
        out = pc.pc_steps(["open zed", "window Zed: hello"])
        self.assertTrue(res.bad(out))
        self.assertEqual(ran, [])


class TurnLog(unittest.TestCase):
    def test_one_line_per_turn(self):
        import tempfile
        from pathlib import Path
        folder = Path(tempfile.mkdtemp())
        patch(self, config, "DATA_DIR", folder)
        turn = turnlog.new(10.0)
        turn.update(first=11.2, end=14.0, trips=1, tools=["pc_steps"])
        turnlog.write(turn, lambda line: None)
        rows = (folder / turnlog.FILE).read_text().splitlines()
        self.assertEqual(rows[0], turnlog.HEADER)
        self.assertTrue(rows[1].endswith(",gemini,1.20,4.00,1,pc_steps"), rows[1])


if __name__ == "__main__":
    unittest.main()
