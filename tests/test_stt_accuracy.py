"""Speech-to-text accuracy settings: big GPU model, CPU safety net, hotwords. All with a fake faster-whisper (no model download)."""
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

from jarvis import config, gpu

LOUD = np.full(16000, 0.2, dtype=np.float32)


def info(temp=60, used=1000, total=6144):
    return gpu.GpuInfo("GTX 1660 SUPER", temp, used, total)


class Fake:
    """A stand-in for faster_whisper: records how every model was built and called."""

    def __init__(self, fail_cuda=False):
        self.built, self.calls, self.fail_cuda = [], [], fail_cuda
        outer = self

        class Model:
            def __init__(self, name, device, compute_type, **kw):
                if device == "cuda" and outer.fail_cuda:
                    raise RuntimeError("cublas64_12.dll not found")
                self.name, self.device = name, device
                outer.built.append((name, device, compute_type))

            def transcribe(self, audio, **kw):
                outer.calls.append((self.name, kw))
                seg = types.SimpleNamespace(text=" hey Jarvis ", avg_logprob=-0.2, no_speech_prob=0.01, compression_ratio=1.0, words=None)
                return [seg], types.SimpleNamespace(duration_after_vad=1.5)

        self.module = types.SimpleNamespace(WhisperModel=Model)


def make(fake, device="auto", gpu_info=None, cuda=True):
    import importlib
    sys.modules.pop("jarvis.stt", None)  # other tests swap in a fake jarvis.stt; load the real one fresh
    stt = importlib.import_module("jarvis.stt")
    # CI sets WHISPER_DEVICE=cpu / WHISPER_MODEL=small.en for the real-model jobs: pin the defaults under test (module is fresh, so this leaks nowhere)
    stt.WHISPER_MODEL, stt.WHISPER_BEAM, stt.WHISPER_DEVICE = "large-v3-turbo", 5, device
    with mock.patch.dict(sys.modules, {"faster_whisper": fake.module}), \
            mock.patch.object(gpu, "read", return_value=gpu_info), mock.patch.object(stt, "_add_nvidia_dll_dirs"), \
            mock.patch.object(config, "WHISPER_BEAM", 5), mock.patch.object(config, "WHISPER_MODEL", "large-v3-turbo"), \
            mock.patch.object(stt.packs, "cuda_installed", return_value=cuda):
        return stt.Transcriber()


class Choice(unittest.TestCase):
    def test_defaults(self):
        # a fresh interpreter with every WHISPER_* variable removed: CI sets some of them (cpu + small.en)
        import json, os, subprocess
        env = {k: v for k, v in os.environ.items() if not k.startswith("WHISPER_")}
        env["GEMINI_API_KEY"] = "fake"
        hub = tempfile.mkdtemp()
        env["HF_HUB_CACHE"] = hub  # what is on disk decides the model, so the test says what is on disk
        code = ("import json; from jarvis import config as c; print(json.dumps([c.WHISPER_MODEL, c.WHISPER_DEVICE, c.WHISPER_CPU_MODEL, "
                "c.WHISPER_COMPUTE, c.WHISPER_BEAM, c.WHISPER_HOTWORDS]))")
        def read():
            out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True,
                                 cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))).stdout.strip().splitlines()[-1]
            return json.loads(out)

        model, device, cpu_model, compute, beam, hotwords = read()
        self.assertEqual((model, device, cpu_model, compute, beam), ("small.en", "auto", "small.en", "int8_float16", 5))
        for word in ("Jarvis", "YouTube", "Chrome", "Google"):
            self.assertIn(word, hotwords)
        have = os.path.join(hub, "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo", "snapshots", "x")
        os.makedirs(have)
        open(os.path.join(have, "model.bin"), "w").close()
        self.assertEqual(read()[0], "large-v3-turbo")  # already on this PC (or the Offline pack): it is used

    def test_cool_gpu_with_room_gets_the_big_model(self):
        fake = Fake()
        t = make(fake, gpu_info=info())
        self.assertEqual(fake.built[0], ("large-v3-turbo", "cuda", "int8_float16"))
        self.assertEqual(t.device, "GPU")

    def test_on_windows_without_the_graphics_card_files_the_gpu_is_not_tried(self):
        fake = Fake()
        with mock.patch.object(sys, "platform", "win32"), mock.patch("builtins.print"):
            make(fake, gpu_info=info(), cuda=False)
        self.assertEqual([b[1] for b in fake.built], ["cpu"])

    def test_hot_gpu_uses_small_on_cpu(self):
        fake = Fake()
        t = make(fake, gpu_info=info(temp=config.GPU_WARN_C))
        self.assertEqual(fake.built, [("small.en", "cpu", "int8")])
        self.assertEqual(t.device, "CPU")

    def test_not_enough_vram_uses_small_on_cpu(self):
        fake = Fake()
        make(fake, gpu_info=info(used=6144 - config.WHISPER_VRAM_MB + 1))
        self.assertEqual(fake.built, [("small.en", "cpu", "int8")])

    def test_no_gpu_uses_small_on_cpu(self):
        fake = Fake()
        make(fake, gpu_info=None)
        self.assertEqual(fake.built, [("small.en", "cpu", "int8")])

    def test_cuda_failure_falls_back_to_small_on_cpu(self):
        fake = Fake(fail_cuda=True)
        with mock.patch("builtins.print"):
            t = make(fake, gpu_info=info())
        self.assertEqual(fake.built, [("small.en", "cpu", "int8")])
        self.assertEqual(t.device, "CPU")

    def test_explicit_cpu_never_asks_the_gpu(self):
        fake = Fake()
        with mock.patch.object(gpu, "read", side_effect=AssertionError("must not ask")):
            make(fake, device="cpu", gpu_info=info())
        self.assertEqual([b[1] for b in fake.built], ["cpu"])

    def test_models_to_download(self):
        with mock.patch.object(config, "WHISPER_DEVICE", "auto"), mock.patch.object(config, "WHISPER_MODEL", "large-v3-turbo"), \
                mock.patch.object(config, "WHISPER_CPU_MODEL", "small.en"):
            self.assertEqual(config.whisper_models(), ["large-v3-turbo", "small.en"])
        with mock.patch.object(config, "WHISPER_DEVICE", "cpu"):
            self.assertEqual(len(config.whisper_models()), 1)


class Transcribing(unittest.TestCase):
    def test_gpu_call_uses_beam_5_and_hotwords(self):
        no_words = mock.patch("jarvis.words.mine", return_value=[])  # words other tests logged are not this test's business
        no_words.start()
        self.addCleanup(no_words.stop)
        fake = Fake()
        t = make(fake, gpu_info=info())
        fake.calls.clear()
        with mock.patch.object(gpu, "read", return_value=info()):
            self.assertEqual(t.transcribe(LOUD), "hey Jarvis")
        name, kw = fake.calls[0]
        self.assertEqual((name, kw["beam_size"]), ("large-v3-turbo", 5))
        self.assertEqual(kw["hotwords"], config.WHISPER_HOTWORDS)
        self.assertNotIn("initial_prompt", kw)  # off by default

    def test_hotwords_and_prompt_can_be_changed_or_switched_off(self):
        fake = Fake()
        t = make(fake, gpu_info=info())
        fake.calls.clear()
        with mock.patch.object(config, "WHISPER_HOTWORDS", ""), mock.patch.object(config, "WHISPER_PROMPT", "Jarvis."), \
                mock.patch.object(gpu, "read", return_value=info()):
            t.transcribe(LOUD)
        kw = fake.calls[0][1]
        self.assertNotIn("hotwords", kw)
        self.assertEqual(kw["initial_prompt"], "Jarvis.")

    def test_cpu_model_stays_greedy(self):
        fake = Fake()
        t = make(fake, gpu_info=None)
        fake.calls.clear()
        t.transcribe(LOUD)
        self.assertEqual(fake.calls[0][1]["beam_size"], config.WHISPER_CPU_BEAM)

    def test_gpu_getting_hot_switches_to_cpu_then_back_when_cool(self):
        fake = Fake()
        t = make(fake, gpu_info=info())
        fake.calls.clear()
        with mock.patch("builtins.print"):
            t._checked_at = -1e9  # force a temperature check now
            with mock.patch.object(gpu, "read", return_value=info(temp=85)):
                t.transcribe(LOUD)
            self.assertEqual((fake.calls[-1][0], t.device), ("small.en", "CPU"))
            t._checked_at = -1e9
            with mock.patch.object(gpu, "read", return_value=info(temp=config.GPU_WARN_C - 2)):
                t.transcribe(LOUD)  # 78 C is under the limit but not under limit - 5: stay on the CPU
            self.assertEqual(t.device, "CPU")
            t._checked_at = -1e9
            with mock.patch.object(gpu, "read", return_value=info(temp=60)):
                t.transcribe(LOUD)
            self.assertEqual((fake.calls[-1][0], t.device), ("large-v3-turbo", "GPU"))

    def test_temperature_is_not_checked_on_every_sentence(self):
        fake = Fake()
        t = make(fake, gpu_info=info())
        with mock.patch.object(gpu, "read", return_value=info()) as read:
            t._checked_at = -1e9
            for _ in range(5):
                t.transcribe(LOUD)
        self.assertEqual(read.call_count, 1)


if __name__ == "__main__":
    unittest.main()
