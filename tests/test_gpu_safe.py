"""GPU-safe defaults: CPU Whisper, small Ollama model, short keep_alive, GPU temperature warning."""
import contextlib
import io
import sys
import types
import unittest
from unittest import mock

from jarvis import config, doctor, gpu


class Defaults(unittest.TestCase):
    def test_defaults_are_gpu_safe(self):
        self.assertEqual(config.OLLAMA_MODEL, "llama3.2:3b")
        self.assertEqual(config.OLLAMA_KEEP_ALIVE, "60s")
        # Whisper defaults are checked in tests/test_stt_accuracy.py (CI overrides them by environment)
        self.assertEqual(config.GPU_WARN_C, 80)

    def test_avatar_is_off_unless_asked(self):
        from jarvis import main
        self.assertIn("--avatar", main.KNOWN_FLAGS)  # opt-in flag only; nothing in config turns it on
        self.assertFalse(hasattr(config, "AVATAR_DEFAULT"))

    def test_ollama_request_uses_keep_alive_from_config(self):
        import inspect
        from jarvis import ollama_brain
        self.assertIn("config.OLLAMA_KEEP_ALIVE", inspect.getsource(ollama_brain))


class WhisperDevice(unittest.TestCase):
    def _transcriber(self, device):
        calls = []

        class Model:
            def __init__(self, name, device, compute_type):
                calls.append((device, compute_type))

            def transcribe(self, *a, **k):
                return ([], None)

        fake = types.SimpleNamespace(WhisperModel=Model)
        with mock.patch.dict(sys.modules, {"faster_whisper": fake}), mock.patch("jarvis.stt.WHISPER_DEVICE", device), \
                mock.patch.object(gpu, "read", return_value=None):
            from jarvis import stt
            t = stt.Transcriber()
        return t, calls

    def test_default_is_cpu_int8_and_never_touches_cuda(self):
        t, calls = self._transcriber("cpu")
        self.assertEqual(calls, [("cpu", "int8")])
        self.assertEqual(t.device, "CPU")

    def test_cuda_opt_in_uses_gpu(self):
        t, calls = self._transcriber("cuda")
        self.assertEqual(calls[0], ("cuda", "int8_float16"))
        self.assertEqual(t.device, "GPU")


class GpuInfo(unittest.TestCase):
    def test_parse(self):
        info = gpu.parse("NVIDIA GeForce GTX 1660 SUPER, 61, 1203, 6144\n")
        self.assertEqual((info.temp_c, info.used_mb, info.total_mb), (61, 1203, 6144))
        self.assertIsNone(gpu.parse("garbage"))
        self.assertIsNone(gpu.parse(""))

    def test_no_nvidia_smi_is_none(self):
        with mock.patch("shutil.which", return_value=None):
            self.assertIsNone(gpu.read())

    def _doctor(self, temp):
        info = gpu.GpuInfo("GTX 1660 SUPER", temp, 1000, 6144)
        with mock.patch.object(gpu, "read", return_value=info), contextlib.redirect_stdout(io.StringIO()) as out:
            return list(doctor._gpu()), out.getvalue()

    def test_doctor_shows_temp_and_vram_and_is_quiet_when_cool(self):
        problems, out = self._doctor(65)
        self.assertEqual(problems, [])
        self.assertIn("65 C", out)
        self.assertIn("1000/6144", out)

    def test_doctor_warns_at_80(self):
        (level, what, fix), = self._doctor(80)[0]
        self.assertEqual(level, "WARN")
        self.assertIn("80", what)

    def test_no_gpu_warns_unless_cpu_was_chosen(self):
        with mock.patch.object(gpu, "read", return_value=None), mock.patch.object(config, "WHISPER_DEVICE", "cpu"), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(list(doctor._gpu()), [])
        for device in ("auto", "cuda"):
            with mock.patch.object(gpu, "read", return_value=None), mock.patch.object(config, "WHISPER_DEVICE", device), \
                    mock.patch("jarvis.packs.wants_offline", return_value=True):
                (level, _, _), = doctor._gpu()
            self.assertEqual(level, "WARN")
        with mock.patch.object(gpu, "read", return_value=None), mock.patch.object(config, "WHISPER_DEVICE", "auto"), \
                mock.patch("jarvis.packs.wants_offline", return_value=False), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(list(doctor._gpu()), [])  # an online install has no card files to miss

    def test_doctor_warns_when_vram_is_too_full_for_the_big_model(self):
        info = gpu.GpuInfo("GTX 1660 SUPER", 60, 5000, 6144)
        with mock.patch.object(gpu, "read", return_value=info), mock.patch.object(config, "WHISPER_DEVICE", "auto"), \
                contextlib.redirect_stdout(io.StringIO()):
            (level, what, _), = doctor._gpu()
        self.assertEqual(level, "WARN")
        self.assertIn("1144 MB", what)


if __name__ == "__main__":
    unittest.main()
