"""Stage clock (wake -> recorder done -> Whisper -> model -> first sound), the target table, and the speed-ups:
greedy Whisper and loading the Ollama model while you are still talking."""
import json
import os
import sys
import tempfile
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "stages.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
os.environ["GEMINI_API_KEY"] = "fake-key"

import numpy as np  # noqa: E402

from jarvis import config, latency  # noqa: E402


class StageClockTests(unittest.TestCase):
    def turn(self, backend="gemini", endpoint=0.8):
        turn = latency.Turn()
        turn.backend, turn.endpoint = backend, endpoint
        turn.mark("wake", 100.0)
        turn.mark("vad_end", 103.0)
        turn.set("transcribe", 0.6)
        turn.set("llm_first_sentence", 0.4)
        turn.set("first_speech", 0.2)
        turn.mark("first_audio", 104.3)  # 1.3 s after the recorder finished
        return turn

    def test_stages_add_up_to_what_you_wait(self):
        turn = self.turn()
        turn.derive()
        self.assertAlmostEqual(turn.steps["wake_to_vad_end"], 3.0, places=3)
        self.assertAlmostEqual(turn.steps["vad_end_to_first_audio"], 1.3, places=3)
        self.assertAlmostEqual(turn.steps["speech_end_to_first_audio"], 2.1, places=3)  # 0.8 endpoint + 1.3
        line = turn.stage_line()
        self.assertIn("first sound 2.10s", line)
        self.assertIn("wait for silence 0.80", line)
        self.assertIn("Whisper 0.60", line)
        self.assertIn("SLOW", line)  # 2.1 s is over the 2 s Gemini target

    def test_ollama_has_its_own_target(self):
        turn = self.turn("ollama")
        turn.derive()
        self.assertIn("OK", turn.stage_line())  # 2.1 s is within 3 s

    def test_no_line_for_typed_chat(self):
        turn = latency.Turn()
        turn.set("llm", 1.0)
        turn.derive()
        self.assertEqual(turn.stage_line(), "")
        self.assertNotIn("speech_end_to_first_audio", turn.steps)

    def test_target_table_in_the_summary(self):
        for backend, wake in (("gemini", 103.4), ("gemini", 105.0), ("ollama", 103.9)):
            turn = self.turn(backend)
            turn.mark("first_audio", wake + 0.0)
            turn.save("x")
        text = latency.summary()
        self.assertIn("against the target", text)
        gemini = [row for row in text.splitlines() if row.startswith("gemini")][-1].split()
        self.assertEqual(gemini[-1], "1/2")  # 1.2 s is within 2 s; 2.8 s is not
        self.assertIn("speech_end_to_first_audio", text)


class WhisperSettingsTests(unittest.TestCase):
    def test_greedy_decoding_and_no_timestamps(self):
        sys.modules.setdefault("faster_whisper", types.ModuleType("faster_whisper"))
        from jarvis import stt
        seen = {}

        class Model:
            def transcribe(self, audio, **kwargs):
                seen.update(kwargs)
                seg = types.SimpleNamespace(text=" hello ", avg_logprob=-0.2, no_speech_prob=0.01, compression_ratio=1.0)
                return [seg], types.SimpleNamespace(duration_after_vad=1.5)
        transcriber = stt.Transcriber.__new__(stt.Transcriber)
        transcriber.model = Model()
        self.assertEqual(transcriber.transcribe(np.full(16000, 0.2, dtype=np.float32)), "hello")  # loud enough to pass the too-quiet check
        self.assertEqual(seen["beam_size"], config.WHISPER_BEAM)  # no beam set on the transcriber = the GPU beam
        self.assertEqual(config.WHISPER_BEAM, 5)
        self.assertEqual(config.WHISPER_CPU_BEAM, 1)  # the CPU safety net stays greedy
        self.assertTrue(seen["without_timestamps"])
        self.assertFalse(seen["condition_on_previous_text"])


LOADS = []


class LoadOnly(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        LOADS.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")


class OllamaWarmTests(unittest.TestCase):
    def test_wake_loads_the_model_once_and_not_again_while_it_is_loaded(self):
        from jarvis.ollama_brain import OllamaBrain
        server = HTTPServer(("127.0.0.1", 0), LoadOnly)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        LOADS.clear()
        brain = OllamaBrain(host=f"http://127.0.0.1:{server.server_port}", model="fake:1b")
        self.assertTrue(brain.warm())
        self.assertFalse(brain.warm())  # a second "hey jarvis" within 30 s must not send another request
        for _ in range(100):
            if LOADS:
                break
            threading.Event().wait(0.05)
        self.assertEqual([path for path, _ in LOADS], ["/api/generate"])
        self.assertEqual(LOADS[0][1]["prompt"], "")  # empty prompt = load only, generate nothing
        self.assertEqual(LOADS[0][1]["model"], "fake:1b")

    def test_warm_failure_is_silent(self):
        from jarvis.ollama_brain import OllamaBrain
        brain = OllamaBrain(host="http://127.0.0.1:1", model="fake:1b")
        brain.warm()  # nothing is listening: must not raise or print into the voice loop
        threading.Event().wait(0.2)

    def test_brain_warms_only_a_local_first_choice(self):
        from jarvis import brain as brain_module
        calls = []
        fake = lambda name: types.SimpleNamespace(name=name, warm=lambda: calls.append(name))  # noqa: E731
        router = brain_module.Brain.__new__(brain_module.Brain)
        router._down, router.clock = {}, lambda: 0.0
        router.backends = [fake("gemini"), fake("ollama")]
        router.warm()
        self.assertEqual(calls, ["gemini"])  # a Gemini-first Brain asks its first backend, which decides what to do
        router.backends = [types.SimpleNamespace(name="gemini")]  # no warm method at all: nothing happens
        router.warm()


if __name__ == "__main__":
    unittest.main()
