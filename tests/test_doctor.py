"""The doctor must name every missing piece and give a fix for it (no audio, GPU or models needed)."""
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "doctor.db")

from jarvis import config, doctor


def levels(check):
    return [level for level, _, _ in check()]


class DoctorTests(unittest.TestCase):
    def setUp(self):
        # Windows CI sets this to skip the real call; the tests here must not inherit it
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("JARVIS_SKIP_MODEL_CHECK", None)

    def test_missing_key_is_a_failure_with_a_fix(self):
        with mock.patch.object(config, "GEMINI_API_KEY", None):
            (level, what, fix), = doctor._env_key()
        self.assertEqual(level, "FAIL")
        self.assertIn("aistudio.google.com", fix)

    def test_key_with_quotes_or_spaces_is_a_failure(self):
        for bad in ('"abc"', "abc def", " abc"):
            with mock.patch.object(config, "GEMINI_API_KEY", bad):
                self.assertEqual(levels(doctor._env_key), ["FAIL"], bad)

    def test_good_key_passes(self):
        with mock.patch.object(config, "GEMINI_API_KEY", "AIzaSyExample"):
            self.assertEqual(levels(doctor._env_key), [])

    def test_ollama_problems_are_warnings_with_a_fix(self):
        with mock.patch("jarvis.ollama_brain.status", return_value=(False, False)):
            (level, what, fix), = doctor._ollama()
        self.assertEqual(level, "WARN")  # optional: Jarvis still runs on Gemini
        self.assertIn("setup.ps1 -Offline", fix)
        with mock.patch("jarvis.ollama_brain.status", return_value=(True, False)):
            (level, what, fix), = doctor._ollama()
        self.assertIn("ollama pull " + config.OLLAMA_MODEL, fix)
        with mock.patch("jarvis.ollama_brain.status", return_value=(True, True)):
            self.assertEqual(list(doctor._ollama()), [])

    def test_no_key_is_fine_when_offline_is_the_default(self):
        with mock.patch.object(config, "GEMINI_API_KEY", None), mock.patch.object(config, "PREFER_BACKEND", "ollama"):
            self.assertEqual(levels(doctor._env_key), [])

    def test_missing_package_names_the_pip_package(self):
        with mock.patch.object(doctor, "PACKAGES", [("no_such_module_xyz", "no-such-package")]):
            (level, what, fix), = doctor._packages()
        self.assertEqual(level, "FAIL")
        self.assertIn("no-such-package", what)
        self.assertIn("pip install -r requirements.txt", fix)

    def test_package_that_raises_oserror_is_reported_not_crashed(self):
        with mock.patch.object(doctor.importlib, "import_module", side_effect=OSError("PortAudio library not found")):
            self.assertEqual(set(levels(doctor._packages)), {"FAIL"})

    def test_missing_voice_gives_the_download_command(self):
        with mock.patch.object(config, "VOICES_DIR", Path(tempfile.mkdtemp())), mock.patch.object(config, "TTS_ENGINE", "piper"):
            (level, what, fix), = doctor._voice()
        self.assertEqual(level, "FAIL")  # Piper is the voice in use, so no voice means no speech
        self.assertIn("download_voices", fix)

    def test_missing_piper_voice_only_warns_while_kokoro_is_the_engine(self):
        with mock.patch.object(config, "VOICES_DIR", Path(tempfile.mkdtemp())), mock.patch.object(config, "TTS_ENGINE", "kokoro"):
            (level, what, fix), = doctor._voice()
        self.assertEqual(level, "WARN")  # it is only the backup voice

    def test_present_voice_passes(self):
        folder = Path(tempfile.mkdtemp())
        (folder / f"{config.PIPER_VOICE}.onnx").write_bytes(b"x")
        (folder / f"{config.PIPER_VOICE}.onnx.json").write_text("{}")
        with mock.patch.object(config, "VOICES_DIR", folder):
            self.assertEqual(levels(doctor._voice), [])

    def test_run_exit_code_follows_failures_only(self):
        def fail():
            yield "FAIL", "broken", "fix it"

        def warn():
            yield "WARN", "slow", "speed it up"

        quiet = {name: lambda: iter(()) for name in
                 ("_packages", "_kokoro", "_voice", "_whisper_model", "_wake_models", "_env_key", "_gemini_model", "_gpu", "_audio")}
        with mock.patch.multiple(doctor, _python=fail, **quiet), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(doctor.run(), 1)
            self.assertIn("Fix: fix it", out.getvalue())
        with mock.patch.multiple(doctor, _python=warn, **quiet), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(doctor.run(), 0)

    def _fake_genai(self, error=None):
        """Stand-in google.genai so no network is touched; returns (modules dict, generate_content mock)."""
        call = mock.Mock(side_effect=error)
        genai = mock.Mock()
        genai.Client.return_value.models.generate_content = call
        google = mock.Mock(genai=genai)
        return {"google": google, "google.genai": genai, "google.genai.types": genai.types}, call

    def test_gemini_model_ok_makes_a_one_token_call(self):
        modules, call = self._fake_genai()
        with mock.patch.dict("sys.modules", modules), mock.patch.object(config, "GEMINI_API_KEY", "k"):
            self.assertEqual(levels(doctor._gemini_model), [])
        self.assertEqual(call.call_args.kwargs["model"], config.GEMINI_MODEL)

    def test_dead_model_fails_with_name_and_hint(self):
        modules, _ = self._fake_genai(RuntimeError("404 NOT_FOUND: model is no longer available"))
        with mock.patch.dict("sys.modules", modules), mock.patch.object(config, "GEMINI_API_KEY", "k"), \
                mock.patch.object(config, "GEMINI_MODEL", "old-model"):
            (level, what, fix), = doctor._gemini_model()
        self.assertEqual(level, "FAIL")
        self.assertIn("old-model", what)
        self.assertIn("GEMINI_MODEL", fix)

    def test_skip_setting_avoids_the_call(self):
        modules, call = self._fake_genai()
        with mock.patch.dict("sys.modules", modules), mock.patch.object(config, "GEMINI_API_KEY", "k"), \
                mock.patch.dict(os.environ, {"JARVIS_SKIP_MODEL_CHECK": "1"}):
            self.assertEqual(levels(doctor._gemini_model), ["WARN"])
        call.assert_not_called()

    def test_no_key_skips_with_warning(self):
        with mock.patch.object(config, "GEMINI_API_KEY", None), mock.patch.object(config, "PREFER_BACKEND", "gemini"):
            self.assertEqual(levels(doctor._gemini_model), ["WARN"])

    def test_default_model_is_current(self):
        self.assertEqual(config.GEMINI_MODEL, os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))


if __name__ == "__main__":
    unittest.main()
