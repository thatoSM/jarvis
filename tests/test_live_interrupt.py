"""Stopping Jarvis in Live mode (roadmap item 2): "hey jarvis" detector, Esc twice, mouse pause, the stop flag before every
PC action, new instructions mid-task, and LIVE_MAX_SECONDS not ending a running task. All fake: no mic, mouse, PC or network.
(Named after test_live so it runs after test_commands, which swaps in a fake Gemini library.)"""
import asyncio
import os
import tempfile
import threading
import time
import types as pytypes
import unittest
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "liveint.db")
os.environ["PC_CONTROL"] = "1"

from jarvis import config, confirm, interrupt, live, stopflag  # noqa: E402
from jarvis.tools import pc  # noqa: E402
from tests.test_live import FakePlayer, FakeSession, FakeSource, audio, content, make, msg, said  # noqa: E402

fc = lambda name, args, i: pytypes.SimpleNamespace(name=name, args=args, id=i)


def tool_call(*calls):
    return msg(tool_call=pytypes.SimpleNamespace(function_calls=list(calls)))


class Base(unittest.TestCase):
    def setUp(self):
        stopflag.clear()
        stopflag.begin_task()  # this thread belongs to the current instruction (an earlier test may have superseded it)
        self._saved = (config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS, config.LIVE_MAX_SECONDS, config.LIVE_TASK_GRACE)
        config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS = 0.3, 1.0
        config.GEMINI_API_KEY = config.GEMINI_API_KEY or "fake"

    def tearDown(self):
        (config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS, config.LIVE_MAX_SECONDS, config.LIVE_TASK_GRACE) = self._saved
        stopflag.clear()
        confirm.set_confirmer(None)


class Detectors(Base):
    def test_esc_twice_fires_on_the_second_press_only(self):
        e = interrupt.EscTwice(window=1.0)
        self.assertFalse(e.feed(10.0))
        self.assertTrue(e.feed(10.6))
        self.assertFalse(e.feed(10.7))  # the pair was used up
        self.assertFalse(e.feed(20.0))
        self.assertFalse(e.feed(21.5))  # too far apart

    def test_mouse_move_by_you_pauses_but_our_own_clicks_do_not(self):
        pauses = []
        acting = [False]
        g = interrupt.MouseGuard(min_px=40, pause=2.0, acting=lambda now: acting[0], on_pause=lambda s, now: pauses.append(s))
        g.feed(100, 100, 0.0)
        g.feed(105, 102, 0.05)  # tremor
        self.assertEqual(pauses, [])
        acting[0] = True  # Jarvis's own click moves the cursor far away
        g.feed(800, 600, 0.10)
        g.feed(900, 700, 0.15)
        self.assertEqual(pauses, [])
        acting[0] = False
        g.feed(905, 700, 0.20)
        self.assertTrue(g.feed(990, 760, 0.25))  # you pushed the mouse
        self.assertEqual(pauses, [2.0])

    def test_stop_phrases(self):
        for t in ("stop", "Hey Jarvis, stop", "no stop it", "cancel", "never mind", "stop stop"):
            self.assertTrue(stopflag.is_stop_phrase(t), t)
        for t in ("open notepad", "what's the stop for the 5 bus", "hey jarvis", "stop the music and then open the browser please"):
            self.assertFalse(stopflag.is_stop_phrase(t), t)
        self.assertTrue(stopflag.is_new_instruction("hey jarvis open notepad"))
        self.assertFalse(stopflag.is_new_instruction("hey jarvis"))
        self.assertFalse(stopflag.is_new_instruction("hey jarvis stop"))

    def test_voice_watcher_fires_fast_and_only_once_per_phrase(self):
        class Mic:
            def listen(self, dtype):
                outer = self

                class S:
                    n = 0

                    def __enter__(s):
                        return s

                    def __exit__(s, *a):
                        return False

                    def read(s, n):
                        import numpy as np
                        time.sleep(0.001)
                        s.n += 1
                        return np.zeros((n, 1), dtype=np.float32), False
                return S()

        class Detector:
            def __init__(self):
                self.calls = 0

            def reset(self):
                pass

            def feed(self, frame):
                self.calls += 1
                return self.calls >= 5  # "hey jarvis" recognised on the 5th frame

        stops = []
        t0 = time.monotonic()
        w = interrupt.VoiceStopWatcher(Mic(), Detector(), lambda r: stops.append((r, time.monotonic() - t0)))
        w.start()
        time.sleep(0.4)
        w.stop()
        self.assertEqual(len(stops), 1)  # the cooldown stops one phrase firing again and again
        self.assertLess(stops[0][1], 0.1)


class StopFlag(Base):
    def test_pause_waits_until_the_mouse_is_still_then_goes_on(self):
        clock = [100.0]
        stopflag.pause_for(2.0, now=100.0)
        slept = []

        def sleep(s):
            slept.append(s)
            clock[0] += s
        self.assertIsNone(stopflag.refusal(sleep=sleep, now=lambda: clock[0]))
        self.assertGreaterEqual(sum(slept), 1.9)

    def test_pause_that_never_ends_gives_up_with_a_clear_message(self):
        clock = [100.0]
        stopflag.pause_for(1000.0, now=100.0)

        def sleep(s):
            clock[0] += s
        text = stopflag.refusal(sleep=sleep, now=lambda: clock[0])
        self.assertIn("PAUSED", text)
        stopflag.clear()

    def test_stop_ends_a_pause_wait_at_once(self):
        stopflag.pause_for(60.0)
        threading.Timer(0.1, lambda: stopflag.request_stop("test")).start()
        t0 = time.monotonic()
        self.assertIn("STOPPED", stopflag.refusal())
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_every_pc_action_checks_the_flag_before_acting(self):
        stopflag.request_stop("voice")
        with mock.patch.object(pc.pcmcp, "client") as client:
            for call in (lambda: pc.pc_look(), lambda: pc.pc_scroll("down"), lambda: pc.pc_wait(1),
                         lambda: pc.pc_click(10, 10), lambda: pc.pc_type("hi", 10, 10), lambda: pc.pc_press("ctrl+l")):
                self.assertIn("STOPPED", call())
            client.assert_not_called()  # nothing reached the PC

    def test_destructive_tool_does_not_ask_when_stopped_and_does_not_run_if_stopped_during_the_question(self):
        ran, asked = [], []

        @confirm.destructive("Delete {name}?")
        def delete_thing(name: str) -> str:
            """Delete it.

            Args:
                name: what
            """
            ran.append(name)
            return "deleted"

        def confirmer(q):
            asked.append(q)
            stopflag.request_stop("Esc twice")  # stopped while the question was open
            return True

        confirm.set_confirmer(confirmer)
        confirm.begin_turn("delete x")
        self.assertIn("STOPPED", delete_thing("x"))
        self.assertEqual((ran, len(asked)), ([], 1))
        self.assertIn("STOPPED", delete_thing("y"))
        self.assertEqual(len(asked), 1)  # stopped before the call: no question at all
        confirm.end_turn()

    def test_superseded_task_gives_up_at_its_next_action_but_a_new_one_runs(self):
        stopflag.begin_task()
        stopflag.supersede()
        self.assertIn("CANCELLED", stopflag.refusal())
        stopflag.begin_task()  # a new tool call starts after the newer instruction
        self.assertIsNone(stopflag.refusal())


class LiveStop(Base):
    def session_with_slow_tool(self, extra=None):
        release = threading.Event()
        ran = []

        def slow_task() -> str:
            """A long PC task."""
            ran.append("start")
            release.wait(5)
            return "done"

        def second() -> str:
            """Second queued step."""
            ran.append("second")
            return "ok"

        script = [msg(server_content=content(input_transcription=said("do the long task"))),
                  tool_call(fc("slow_task", {}, "1"), fc("second", {}, "2")),
                  msg(server_content=content(output_transcription=said("Stopped."), model_turn=audio(), turn_complete=True))] + (extra or [])
        return FakeSession([script]), [slow_task, second], release, ran

    def test_receive_loop_keeps_reading_while_a_tool_runs(self):
        """Part 3: a transcript that arrives while a tool is still running is read at once (it used to wait for the tool)."""
        release = threading.Event()

        def slow_task() -> str:
            """A long task."""
            release.wait(5)
            return "done"

        script = [tool_call(fc("slow_task", {}, "1")), 0.1,
                  msg(server_content=content(input_transcription=said("stop"))), 0.3,
                  msg(server_content=content(output_transcription=said("Stopped."), model_turn=audio(), turn_complete=True))]
        session = FakeSession([script])
        session.wait_for_tool_answer = False  # the next messages arrive while the tool still runs
        s, _ = make(session, tools=[slow_task])
        t0 = time.monotonic()
        s.converse(None, say=lambda *_: None)
        took = time.monotonic() - t0
        release.set()
        self.assertLess(took, 3)
        self.assertIn("STOPPED", session.tool_responses[0].response["result"])

    def test_stop_during_a_running_task_answers_gemini_in_under_half_a_second_and_skips_queued_calls(self):
        session, tools, release, ran = self.session_with_slow_tool()
        s, _ = make(session, tools=tools)
        lines = []
        t0 = time.monotonic()
        threading.Timer(0.5, lambda: stopflag.request_stop("voice: hey jarvis", s.clock())).start()
        stop_at = []
        threading.Timer(0.5, lambda: stop_at.append(time.monotonic())).start()

        def watch():
            while not session.tool_responses:
                time.sleep(0.005)
            stop_at.append(time.monotonic())
        th = threading.Thread(target=watch)
        th.start()
        s.converse(None, say=lines.append)
        release.set()
        th.join()
        self.assertEqual(ran, ["start"])  # the queued second call never started
        got = {r.name: r.response["result"] for r in session.tool_responses}
        self.assertIn("STOPPED", got["slow_task"])
        self.assertIn("STOPPED", got["second"])
        self.assertLess(stop_at[1] - stop_at[0], 0.5)  # the model hears about the stop within the 0.5 s target
        self.assertTrue(s.stop_reactions and s.stop_reactions[0] < 0.5)

    def test_stop_clears_the_audio_that_is_playing(self):
        player = FakePlayer()
        player.busy = lambda: bool(player.audio)
        session = FakeSession([[msg(server_content=content(input_transcription=said("tell me a story"))),
                                msg(server_content=content(model_turn=audio(b"\1\0" * 10))),
                                msg(server_content=content(turn_complete=True))]])
        s = live.LiveSession(connect=make(session)[1], source_factory=FakeSource, player_factory=lambda: player,
                             models=["m"], probe=lambda: True)
        config.FOLLOWUP_SECONDS = 1.0
        threading.Timer(0.3, lambda: stopflag.request_stop("Esc twice", s.clock())).start()
        lines = []
        s.converse(None, say=lines.append)
        self.assertEqual(player.audio, [])
        self.assertTrue(any("[live] stopped" in l for l in lines))
        self.assertLess(s.stop_reactions[0], 0.5)

    def test_audio_after_a_stop_is_dropped_new_answer_after_turn_complete_plays(self):
        s, _ = make(FakeSession([]))
        convo = live._Convo(time.monotonic)
        player = FakePlayer()
        convo.drop_audio = True
        run = lambda c: asyncio.run(s._on_content(c, player, convo, lambda *_: None))
        run(content(model_turn=audio(b"\1\0" * 5)))
        self.assertEqual(player.audio, [])
        run(content(turn_complete=True))
        run(content(model_turn=audio(b"\2\0" * 5)))
        self.assertEqual(len(player.audio), 1)

    def test_you_said_stop_transcript_is_a_slower_backup(self):
        s, _ = make(FakeSession([]))
        convo = live._Convo(time.monotonic)
        asyncio.run(s._on_content(content(input_transcription=said("Hey Jarvis, stop")), FakePlayer(), convo, lambda *_: None))
        self.assertTrue(stopflag.is_stopped())

    def test_a_new_instruction_after_a_stop_lets_the_next_tool_call_run(self):
        ran = []

        def open_thing() -> str:
            """Open."""
            ran.append(1)
            return "opened"
        stopflag.request_stop("Esc twice")
        s, _ = make(FakeSession([]), tools=[open_thing])
        convo = live._Convo(time.monotonic)
        s._handle_stop(convo, FakePlayer(), lambda *_: None)
        sess = FakeSession([])
        types = pytypes.SimpleNamespace(FunctionResponse=lambda **kw: pytypes.SimpleNamespace(**kw))
        call = pytypes.SimpleNamespace(function_calls=[fc("open_thing", {}, "1")])
        asyncio.run(s._on_tool_call(sess, types, call, convo))  # no new words yet: still stopped
        self.assertEqual(ran, [])
        convo.user_text += "hey jarvis open the thing instead"
        asyncio.run(s._on_tool_call(sess, types, call, convo))
        self.assertEqual(ran, [1])
        self.assertFalse(stopflag.is_stopped())

    def test_cancellation_from_gemini_supersedes_the_running_task(self):
        gens = []

        def probe_task() -> str:
            """Task."""
            stopflag.begin_task()
            gens.append(1)
            return "x"
        script = [msg(server_content=content(input_transcription=said("go"))),
                  msg(tool_call_cancellation=pytypes.SimpleNamespace(ids=["1"])),
                  msg(server_content=content(model_turn=audio(), output_transcription=said("ok"), turn_complete=True))]
        s, _ = make(FakeSession([script]), tools=[probe_task])
        stopflag.begin_task()
        lines = []
        s.converse(None, say=lines.append)
        self.assertTrue(any("cancelled" in l for l in lines))

    def test_mic_is_not_muted_while_a_tool_runs_so_you_can_give_a_new_instruction(self):
        seen = {}

        class Src(FakeSource):
            def __init__(self, mic, muted):
                super().__init__(mic, muted)
                seen["muted"] = muted
        session, tools, release, ran = self.session_with_slow_tool()
        s = live.LiveSession(connect=make(session, tools=tools)[1], source_factory=Src, player_factory=FakePlayer,
                             tools=tools, models=["m"], probe=lambda: True)
        threading.Timer(0.4, lambda: seen.setdefault("during", seen["muted"]())).start()
        threading.Timer(0.5, lambda: stopflag.request_stop("test")).start()
        s.converse(None, say=lambda *_: None)
        release.set()
        self.assertEqual(seen["during"], False)

    def test_live_max_seconds_does_not_end_a_running_task_but_does_end_an_idle_chat(self):
        config.LIVE_MAX_SECONDS = 0.3
        session, tools, release, ran = self.session_with_slow_tool()
        s, _ = make(session, tools=tools)
        threading.Timer(1.0, release.set).start()  # the task runs for 1 s, longer than LIVE_MAX_SECONDS
        t0 = time.monotonic()
        s.converse(None, say=lambda *_: None)
        self.assertGreaterEqual(time.monotonic() - t0, 1.0)
        self.assertEqual({r.name: r.response["result"] for r in session.tool_responses}["slow_task"], "done")
        # an idle conversation with nothing running still ends at the limit
        config.LIVE_NO_SPEECH_SECONDS = 60
        s2, _ = make(FakeSession([]))
        t0 = time.monotonic()
        s2.converse(None, say=lambda *_: None)
        self.assertLess(time.monotonic() - t0, 1.5)


class Wiring(Base):
    def test_main_builds_the_voice_stop_detector_from_the_wake_model(self):
        from jarvis import main
        listener = pytypes.SimpleNamespace(wake=pytypes.SimpleNamespace(predict=lambda c: {"hey_jarvis": 0.0}, reset=lambda: None),
                                           _boost=lambda chunk, speech=False: chunk)
        watcher = main.live_voice_stop(listener)(object(), lambda r: None)
        self.assertIsInstance(watcher, interrupt.VoiceStopWatcher)
        self.assertEqual(watcher.detector.threshold, config.INTERRUPT_THRESHOLD)


if __name__ == "__main__":
    unittest.main()
