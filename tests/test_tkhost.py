"""One shared tkinter thread: the sign, the overlay and the caption bar are shown and hidden 50 times each without a crash
("Tcl_AsyncDelete: async handler deleted by the wrong thread"). Skipped where there is no desktop (plain Linux CI); runs on Windows CI."""
import os
import subprocess
import sys
import textwrap
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CODE = textwrap.dedent('''
    import gc, sys, threading, time
    from jarvis import captions, overlay, sight, tkhost
    if not tkhost.start():
        print("NO DESKTOP"); sys.exit(0)
    sign, ov = sight.TkSign(), overlay.TkOverlay()
    model = captions.CaptionModel()
    for i in range(50):
        sign.show(paused=bool(i % 2), reason="test"); sign.hide()
        ov.banner("hello", 0.3); ov.draw(100, 100, "click", 0.3); ov.clear()
        bar = captions.CaptionBar(model, log=lambda *_: None)
        assert bar.start(), bar.error
        bar.close()
    ov.close()
    time.sleep(0.5)
    threads = [t.name for t in threading.enumerate() if t.name in ("tk-host", "sight-sign", "overlay", "caption-bar")]
    assert threads == ["tk-host"], threads   # exactly ONE tk thread
    gc.collect()  # from the main thread: must not touch tk objects
    print("OK")
''')


class SharedTkThread(unittest.TestCase):
    def test_show_and_hide_50_times_then_exit_cleanly(self):
        out = subprocess.run([sys.executable, "-c", CODE], cwd=ROOT, env=dict(os.environ, PYTHONPATH=ROOT, GEMINI_API_KEY="test"),
                             capture_output=True, text=True, timeout=180)
        if "NO DESKTOP" in out.stdout:
            self.skipTest("no desktop here")
        self.assertEqual(out.returncode, 0, out.stderr[-1500:])   # the old crash exited with 2147483651
        self.assertIn("OK", out.stdout, out.stderr[-1500:])
        self.assertNotIn("Tcl_AsyncDelete", out.stderr)


if __name__ == "__main__":
    unittest.main()
