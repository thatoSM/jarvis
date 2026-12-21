"""The helper is never started through pythonw / `python -m uv`; a silent helper fails in 20 s; checkall's audio and 503 rules."""
import asyncio
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_commands  # noqa: E402,F401
from jarvis import checkall, config, pcmcp  # noqa: E402


class UvLaunch(unittest.TestCase):
    def test_uv_exe_next_to_python_is_called_directly(self):
        with tempfile.TemporaryDirectory() as d:
            exe = "uv.exe" if os.name == "nt" else "uv"
            (Path(d) / exe).write_text("x")
            with mock.patch.object(pcmcp.sys, "executable", str(Path(d) / "pythonw.exe")):
                self.assertEqual(pcmcp.uv_command(), [str(Path(d) / exe)])

    def test_no_uv_is_a_clear_error_never_python_dash_m_uv(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(pcmcp.sys, "executable", str(Path(d) / "pythonw.exe")), \
                mock.patch.object(pcmcp.shutil, "which", return_value=None):
            with self.assertRaises(pcmcp.PcError):
                pcmcp.uv_command()

    def test_commands_never_contain_dash_m_uv(self):
        pcmcp._PY.clear()
        seen = []

        def run(cmd):
            seen.append(cmd)
            return mock.Mock(returncode=1, stdout="", stderr="boom")
        with mock.patch.object(pcmcp, "uv_command", return_value=["C:\\v\\uv.exe"]), mock.patch.object(config, "PC_MCP_COMMAND", ""):
            self.assertIsNone(pcmcp.helper_python(run))
            pcmcp._PY["py"] = None
            cmd = pcmcp.default_command()
        pcmcp._PY.clear()
        self.assertEqual(cmd[:3], ["C:\\v\\uv.exe", "tool", "run"])
        for c in seen + [cmd]:
            self.assertNotIn("-m", c[:2])
            self.assertNotIn("uv", c[1:2])


class Handshake(unittest.TestCase):
    def test_a_silent_helper_fails_within_the_limit_with_a_reason(self):
        silent = [sys.executable, "-c", "import time; time.sleep(60)"]
        client = pcmcp.McpClient(command=silent)
        client.handshake_timeout = 1.5
        began = time.monotonic()
        with self.assertRaises(pcmcp.PcError) as ctx:
            client.start(timeout=None)
        self.assertLess(time.monotonic() - began, 10)
        self.assertIn("handshake", str(ctx.exception))

    def test_default_handshake_limit_is_20_seconds(self):
        self.assertEqual(config.PC_HANDSHAKE_TIMEOUT, 20)

    def test_shutdown_loop_does_not_raise_on_a_running_loop(self):
        loop = asyncio.new_event_loop()

        async def inside():
            pcmcp.McpClient._shutdown_loop(asyncio.get_running_loop())  # used to raise "Cannot close a running event loop"
        loop.run_until_complete(inside())
        pcmcp.McpClient._shutdown_loop(loop)
        self.assertTrue(loop.is_closed())


class CheckallRules(unittest.TestCase):
    def test_junk_audio_is_not_trusted(self):
        self.assertIsNotNone(checkall.audio_problem(np.array([6e198, 1.0])))
        self.assertIsNotNone(checkall.audio_problem(np.array([np.nan, 0.1])))
        self.assertIsNotNone(checkall.audio_problem(np.array([1.5])))
        self.assertIsNotNone(checkall.audio_problem(np.array([])))
        self.assertIsNone(checkall.audio_problem(np.array([0.1, -0.9, 0.0])))

    def test_mic_with_junk_recording_is_not_tested(self):
        sd = mock.Mock()
        sd.rec.return_value = np.zeros((32000, 1), dtype=np.float32)
        sd.playrec.return_value = np.full((24000 + 4800, 1), 6e198)
        sd.default.device = (0, 1)
        state = {}
        with mock.patch.dict(sys.modules, {"sounddevice": sd}), mock.patch("jarvis.micpick.device_index", return_value=0):
            res = checkall.check_mic(state, lambda *_: None)
        self.assertEqual(res.status, checkall.SKIP)
        self.assertFalse(state["mic"])

    def test_play_and_record_uses_one_stream(self):
        sd = mock.Mock()
        sd.default.device = (0, 3)
        sd.playrec.return_value = np.zeros((20000, 1), dtype=np.float32)
        checkall.play_and_record(sd, np.zeros(16000, dtype=np.float32), 5)
        self.assertEqual(sd.playrec.call_count, 1)
        sd.play.assert_not_called()
        sd.rec.assert_not_called()

    def test_503_is_not_tested_not_fail(self):
        self.assertTrue(checkall.is_unavailable(RuntimeError("503 UNAVAILABLE. The model is overloaded")))
        self.assertTrue(checkall.is_unavailable(RuntimeError("429 RESOURCE_EXHAUSTED")))
        self.assertFalse(checkall.is_unavailable(RuntimeError("404 NOT_FOUND model")))

    def test_background_jarvis_is_stopped_and_started_again(self):
        calls = []
        with mock.patch("jarvis.runtime.lock_holder", return_value="99999"), \
                mock.patch("jarvis.autostart.stop_running", side_effect=lambda: calls.append("stop")), \
                mock.patch.object(checkall.time, "sleep"):
            self.assertTrue(checkall._stop_background(lambda *_: None))
        self.assertEqual(calls, ["stop"])
        with mock.patch("subprocess.Popen") as popen:
            checkall._restart_background(True, lambda *_: None)
            self.assertIn("jarvis.autostart", popen.call_args[0][0])
            popen.reset_mock()
            checkall._restart_background(False, lambda *_: None)
            popen.assert_not_called()

    def test_check_started_by_the_tray_does_not_kill_its_parent(self):
        with mock.patch("jarvis.runtime.lock_holder", return_value=str(os.getppid())), \
                mock.patch("jarvis.autostart.stop_running") as stop:
            self.assertFalse(checkall._stop_background(lambda *_: None))
            stop.assert_not_called()


if __name__ == "__main__":
    unittest.main()
