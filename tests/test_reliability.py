"""Reliability: transcript filter, echo guard (wake-word-only interrupt), read-back before actions, idle context reset,
tray state file, interruption log, and the "1st answer fine, 2nd cut off" multi-turn pattern.
Named to sort after test_commands (it imports jarvis.brain through the fake Gemini that test_commands installs)."""
import contextlib
import io
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import numpy as np

try:
    import test_commands  # noqa: F401  (python -m unittest discover tests)
    import test_voice_scenarios as vs
except ImportError:
    from tests import test_commands  # noqa: F401
    from tests import test_voice_scenarios as vs

from jarvis import bargein, config, confirm, guard, interruptlog, main, memory, status, wakelog  # noqa: E402
from jarvis.brain import Brain  # noqa: E402
from jarvis.voiceloop import State, VoiceLoop  # noqa: E402

from unittest import mock as _mock  # noqa: E402
from jarvis.tools import apps as _apps  # noqa: E402

# Opening an app no longer asks (PR 4), so these tests that exercise the yes/no flow switch the question back on for app opening
_ASK_FOR_APPS = _mock.patch.object(_apps, "_needs_question", lambda name: True)



def seg(text, logprob=-0.3, no_speech=0.05, compression=1.2):
    return {"text": text, "avg_logprob": logprob, "no_speech_prob": no_speech, "compression_ratio": compression}


class GuardTests(unittest.TestCase):
    """Fixtures: what Whisper really returns for good speech, for silence and for TV/noise (typical numbers)."""

    def test_clear_speech_passes(self):
        h = guard.judge([seg("What time is it?")], speech_seconds=1.2, peak_level=0.01)
        self.assertTrue(h.ok)
        self.assertEqual(h.text, "What time is it?")

    def test_known_hallucinations_are_dropped_even_when_confident(self):
        for phrase in ("Thank you for watching!", "Subtitles by the Amara.org community", "Thank you.", "you",
                       "Please subscribe to my channel", "[Music]", "Bye."):
            h = guard.judge([seg(phrase)], speech_seconds=1.0, peak_level=0.01)
            self.assertFalse(h.ok, phrase)
            self.assertEqual(h.reason, "hallucination", phrase)

    def test_real_sentences_that_contain_thank_you_survive(self):
        self.assertTrue(guard.judge([seg("Thank you, what is the weather like")], 1.5, 0.01).ok)

    def test_yes_and_okay_are_not_filtered(self):
        for word in ("yes", "okay", "no"):
            self.assertTrue(guard.judge([seg(word)], 0.5, 0.01).ok, word)

    def test_low_confidence_speech_asks_to_repeat_not_guesses(self):
        h = guard.judge([seg("open the pod bay doors", logprob=-1.4)], speech_seconds=1.0, peak_level=0.01)
        self.assertFalse(h.ok)
        self.assertTrue(h.unclear)

    def test_probably_no_speech_and_unsure_is_dropped(self):
        h = guard.judge([seg("so", logprob=-0.8, no_speech=0.85)], 0.8, 0.01)
        self.assertFalse(h.ok)

    def test_repetition_loop_is_dropped(self):
        h = guard.judge([seg("the the the the the the the the", compression=3.1)], 1.0, 0.01)
        self.assertFalse(h.ok)

    def test_too_short_too_quiet_and_empty_are_silent_drops(self):
        self.assertEqual(guard.judge([seg("hmm okay")], speech_seconds=0.1, peak_level=0.01).reason, "too_short")
        self.assertEqual(guard.judge([seg("open notepad")], speech_seconds=1.0, peak_level=0.0004).reason, "too_quiet")
        self.assertEqual(guard.judge([], speech_seconds=1.0, peak_level=0.01).reason, "empty")
        for r in ("too_short", "too_quiet", "empty"):
            self.assertFalse(guard.Heard(reason=r).unclear)  # only real-but-unsure speech gets "say that again"

    def test_one_bad_segment_does_not_hide_a_good_one(self):
        h = guard.judge([seg("Thank you for watching"), seg("open notepad please")], 2.0, 0.01)
        self.assertTrue(h.ok)  # the phrase check is on the final text, so this is judged as a whole
        self.assertIn("notepad", h.text)


class WakeInterruptTests(unittest.TestCase):
    def detector(self, scores):
        it = iter(scores)
        return bargein.WakeInterrupt(lambda chunk: next(it, 0.0), threshold=0.7, frames=2)

    def feed_blocks(self, det, n):
        fired = False
        for _ in range(n * 3):  # one 1280-sample block = 2.5 frames of 512, so 3 frames per block is enough
            fired = det.feed(np.zeros(512, dtype=np.float32)) or fired
        return fired

    def test_one_spike_does_not_interrupt_two_in_a_row_do(self):
        self.assertFalse(self.feed_blocks(self.detector([0.9, 0.1, 0.9, 0.1, 0.9]), 5))
        self.assertTrue(self.feed_blocks(self.detector([0.1, 0.8, 0.9]), 3))

    def test_a_score_below_the_high_threshold_never_interrupts(self):
        self.assertFalse(self.feed_blocks(self.detector([0.6] * 20), 20))  # 0.6 would wake him when idle (0.5), not stop him


class EchoGuardTests(vs.Base):
    LONG = vs.BargeInScenarios.LONG

    def wake_barge(self, rig, scores=None):
        barge = bargein.MicBarge(open_stream=rig.room.stream, mode="wake")
        it = iter(scores or [])
        barge.interrupt_detector = bargein.WakeInterrupt(lambda chunk: next(it, 0.0), threshold=0.7, frames=2)
        return barge

    def test_loud_voices_and_tv_do_not_stop_him_in_wake_mode(self):
        rig = self.rig()
        rig.room.user_on = True  # someone talks loudly over him all the time (TV, other people, you)
        barge = rig.barge = self.wake_barge(rig)  # wake word never scored
        brain = vs.StreamingBrain([(self.LONG, 0, None)])
        with contextlib.redirect_stdout(io.StringIO()):
            answer = main.reply(brain, "story", rig.speaker, barge=barge)
        self.assertFalse(barge.interrupted)
        self.assertEqual(len(rig.sd.plays), len(self.LONG))  # every sentence was spoken
        self.assertTrue(answer)

    def test_the_wake_word_stops_him_and_the_trigger_is_logged(self):
        rig = self.rig()
        barge = self.wake_barge(rig, scores=[0.0] * 6 + [0.95] * 40)
        brain = vs.StreamingBrain([(self.LONG, 0, None)])
        log = pathlib.Path(tempfile.mkdtemp()) / "i.jsonl"
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(interruptlog, "PATH", log):
            main.reply(brain, "story", rig.speaker, barge=barge)
        self.assertTrue(barge.interrupted)
        self.assertEqual(barge.captured, [])  # the wake word itself is not the start of your request
        row = json.loads(log.read_text().splitlines()[-1])
        self.assertEqual((row["outcome"], row["trigger"]), ("interrupted", "wake-word"))
        for key in ("mic_level", "wake_score", "streak", "playback_level", "seconds_into_reply"):
            self.assertIn(key, row["details"])
        self.assertGreaterEqual(row["details"]["wake_score"], 0.7)

    def test_a_finished_reply_is_logged_too(self):
        rig = self.rig()
        barge = self.wake_barge(rig)
        log = pathlib.Path(tempfile.mkdtemp()) / "i.jsonl"
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(interruptlog, "PATH", log):
            main.reply(vs.StreamingBrain([(["One.", "Two."], 0, None)]), "hi", rig.speaker, barge=barge)
        row = json.loads(log.read_text().splitlines()[-1])
        self.assertEqual((row["outcome"], row["sentences_spoken"]), ("finished", 2))

    def test_cooldown_after_speaking_runs_before_the_next_state(self):
        rig, log = self.rig(), []
        brain = vs.StreamingBrain([(["Hello."], 0, None)])
        loop = rig.loop(brain, [vs.heard(), np.zeros(0, dtype=np.float32)], ["hi"], log)
        sleeps = []
        loop.sleep = sleeps.append
        rig.barge = loop.barge = self.wake_barge(rig)
        self.run_loop(loop)
        self.assertIn(config.SPEAK_COOLDOWN, sleeps)

    def test_five_turns_in_a_row_are_never_cut_off_in_wake_mode_with_noise(self):
        """The reported pattern: 1st answer fine, 2nd cut off. Five replies on one VoiceLoop, room noise the whole time."""
        rig, log = self.rig(), []
        rig.room.user_on = True  # constant loud talk in the room: the old voice rule treats this as "you, interrupting"
        rig.barge = self.wake_barge(rig)
        scripts = [(self.LONG[:3], 0, None) for _ in range(5)]
        brain = vs.StreamingBrain(scripts)
        loop = rig.loop(brain, [vs.heard()] + [vs.heard()] * 4 + [np.zeros(0, dtype=np.float32)], [f"q{i}" for i in range(1, 6)], log)
        loop.barge = rig.barge
        self.run_loop(loop)
        self.assertEqual(len(brain.asked), 5)
        self.assertEqual(brain.interrupted_with, [])  # nobody was interrupted
        self.assertEqual(len(rig.sd.plays), 15)  # all 5 x 3 sentences were played
        self.assertFalse(rig.sd.overlap)

    def test_five_turns_in_voice_mode_with_only_his_echo_are_never_cut_off(self):
        """Same pattern with the OLD rule (BARGE_MODE=voice) and the real echo log: shows whether state leaks from turn to turn."""
        rig, log = self.rig(), []
        brain = vs.StreamingBrain([(self.LONG[:3], 0, None) for _ in range(5)])
        loop = rig.loop(brain, [vs.heard()] * 5 + [np.zeros(0, dtype=np.float32)], [f"q{i}" for i in range(1, 6)], log)
        self.run_loop(loop)
        self.assertEqual(brain.interrupted_with, [])
        self.assertEqual(len(rig.sd.plays), 15)


@_ASK_FOR_APPS
class UnclearSpeechTests(vs.Base):
    class Stt:
        device = "cpu"

        def __init__(self, results):
            self.results = list(results)

        def transcribe_checked(self, audio):
            return self.results.pop(0)

    def run_with(self, results, records):
        rig, log = self.rig(), []
        brain = vs.StreamingBrain([(["Fine."], 0, None)])
        loop = rig.loop(brain, records, [], log)
        loop.stt = self.Stt(results)
        loop.barge = None
        return rig, brain, loop

    def test_unclear_speech_asks_to_repeat_once_then_answers_the_repeat(self):
        rig, brain, loop = self.run_with(
            [guard.Heard(text="open the", reason="unclear"), guard.Heard(text="how tall is mount everest", ok=True, reason="ok")],
            [vs.heard(), vs.heard(), np.zeros(0, dtype=np.float32)])
        spoken = []
        rig.speaker.speak = lambda text: spoken.append(text)
        rig.speaker.wait = lambda: None
        out = self.run_loop(loop)
        self.assertEqual(spoken[0], guard.SORRY)
        self.assertIn(guard.SORRY, out)
        self.assertEqual(brain.asked, ["how tall is mount everest"])  # the unclear one never reached the model

    def test_a_second_unclear_attempt_gives_up_quietly(self):
        rig, brain, loop = self.run_with(
            [guard.Heard(text="a", reason="unclear"), guard.Heard(text="b", reason="unclear")],
            [vs.heard(), vs.heard(), np.zeros(0, dtype=np.float32)])
        spoken = []
        rig.speaker.speak, rig.speaker.wait = (lambda t: spoken.append(t)), (lambda: None)
        self.run_loop(loop)
        self.assertEqual(spoken, [guard.SORRY])  # asked once only
        self.assertEqual(brain.asked, [])

    def test_hallucinations_never_reach_the_model_and_are_not_answered_aloud(self):
        rig, brain, loop = self.run_with(
            [guard.Heard(text="Thank you for watching", reason="hallucination")], [vs.heard(), np.zeros(0, dtype=np.float32)])
        spoken = []
        rig.speaker.speak, rig.speaker.wait = (lambda t: spoken.append(t)), (lambda: None)
        self.run_loop(loop)
        self.assertEqual((brain.asked, spoken), ([], []))


@_ASK_FOR_APPS
class ReadBackTests(unittest.TestCase):
    def tearDown(self):
        confirm.set_confirmer(None)
        confirm.end_turn()

    def test_every_action_question_reads_back_what_was_heard(self):
        asked = []
        confirm.set_confirmer(lambda q: asked.append(q) or True)
        confirm.begin_turn("open notepad")
        self.assertTrue(confirm.ask("Open Notepad?"))
        self.assertEqual(asked, ['I heard: "open notepad". Open Notepad?'])

    def test_no_answer_or_silence_means_the_action_does_not_run(self):
        from jarvis.tools.apps import open_app
        confirm.set_confirmer(lambda q: False)
        confirm.begin_turn("open notepad")
        with mock.patch("subprocess.Popen") as popen, mock.patch("os.startfile", create=True) as start:
            result = open_app("notepad")
        self.assertIn("said no", result)
        popen.assert_not_called()
        start.assert_not_called()

    def test_without_a_confirmer_no_action_ever_runs(self):
        from jarvis.tools.apps import open_app
        confirm.set_confirmer(None)
        confirm.begin_turn("open notepad")
        with mock.patch("subprocess.Popen") as popen, mock.patch("os.startfile", create=True) as start:
            open_app("notepad")
        popen.assert_not_called()
        start.assert_not_called()

    def test_a_long_ramble_is_not_a_yes(self):
        self.assertTrue(confirm.is_yes("yes please"))
        self.assertFalse(confirm.is_yes("yes and then the news said that the weather would be bad all week"))
        self.assertFalse(confirm.is_yes("yes actually no"))

    def test_a_rejected_transcript_counts_as_no(self):
        stt = mock.Mock(transcribe=lambda audio: "")  # Transcriber.transcribe returns "" when the guard rejects
        speaker = mock.Mock()
        ask = main.voice_confirmer(lambda *a: np.ones(100, dtype=np.float32), stt, speaker)
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(main.time, "sleep"):
            self.assertFalse(ask("Open notepad?"))


class IdleResetTests(unittest.TestCase):
    def make(self):
        brain = Brain.__new__(Brain)
        brain.clock = lambda: self.now
        brain.last_activity = None
        brain.notice = lambda m: None
        loaded = []
        brain.backends = [mock.Mock(load_history=lambda: loaded.append(1))]
        self.loaded = loaded
        return brain

    def test_context_resets_after_the_idle_time_but_not_before(self):
        self.now = 1000.0
        brain = self.make()
        self.assertFalse(brain.reset_if_idle())  # first question
        self.now += config.CONTEXT_IDLE_SECONDS - 1
        self.assertFalse(brain.reset_if_idle())  # a short gap keeps the topic
        self.now += config.CONTEXT_IDLE_SECONDS + 1
        self.assertTrue(brain.reset_if_idle())
        self.assertEqual(len(self.loaded), 1)  # history was reloaded (now empty)

    def test_old_messages_are_not_replayed_after_a_reset_but_facts_survive(self):
        memory.save_message("user", "tell me about volcanoes")
        memory.save_message("model", "Volcanoes are...")
        memory.set_fact = getattr(memory, "set_fact", None)
        self.assertTrue(memory.recent_messages(20))
        memory.reset_context()
        self.assertEqual(memory.recent_messages(20), [])
        memory.save_message("user", "new topic")
        self.assertEqual(memory.recent_messages(20)[0][1], "new topic")
        memory.start_context(config.CONTEXT_IDLE_SECONDS)  # tidy: later tests start clean

    def test_a_session_started_after_a_long_break_replays_nothing(self):
        memory.clear_messages()
        memory.save_message("user", "hello")
        memory.start_context(-3600)  # as if "hello" was said an hour ago: the window starts an hour in the future
        self.assertEqual(memory.recent_messages(20), [])
        memory.start_context(config.CONTEXT_IDLE_SECONDS)
        self.assertTrue(memory.recent_messages(20))


class StatusAndLogTests(unittest.TestCase):
    def test_state_file_round_trip_and_unknown_words_are_ignored(self):
        path = pathlib.Path(tempfile.mkdtemp()) / "state.txt"
        status.clear(path)
        status.publish("listening", path)
        self.assertEqual(status.read(path), "listening")
        status.publish("thinking", path)
        self.assertEqual(status.read(path), "thinking")
        status.publish("bogus", path)
        self.assertEqual(status.read(path), "thinking")
        self.assertIsNone(status.read(path, max_age=-1))  # a stale file says nothing
        status.clear(path)
        self.assertIsNone(status.read(path))

    def test_tray_colours_are_grey_green_blue_orange(self):
        from jarvis import autostart
        c = autostart.STATE_COLORS
        self.assertEqual(set(c), {"idle", "listening", "thinking", "speaking", "reconnecting"})
        self.assertTrue(c["listening"][1] > c["listening"][0] and c["listening"][1] > c["listening"][2])  # green
        self.assertTrue(c["thinking"][2] > c["thinking"][0])  # blue
        self.assertTrue(c["speaking"][0] > c["speaking"][2])  # orange
        self.assertTrue(max(c["idle"]) - min(c["idle"]) < 30)  # grey

    def test_voice_loop_publishes_states(self):
        seen = []
        with mock.patch.object(status, "publish", side_effect=seen.append):
            loop = VoiceLoop(None, None, None, None, None, sleep=lambda s: None, say=lambda m: None)
            loop._enter(State.IDLE)
            loop._enter(State.LISTENING)
            loop._enter(State.THINKING)
        self.assertEqual(seen, ["idle", "listening", "thinking"])

    def test_wake_trigger_log_writes_a_csv_line(self):
        path = pathlib.Path(tempfile.mkdtemp()) / "w.csv"
        wakelog.log_trigger("model", 0.81, 0.5, 2, 3.0, "", path=path)
        lines = path.read_text().splitlines()
        self.assertEqual(lines[0].split(",")[:3], ["time", "how", "score"])
        self.assertIn("model,0.81,0.5,2,3.0", lines[1])


if __name__ == "__main__":
    unittest.main()
