"""SPEED JOB item 0: Google's hearing and this PC's own are compared. The pairs are wrong lines from the real log."""
import asyncio
import sys
import tempfile
import time
import types
import unittest
import unittest.mock
from pathlib import Path

sys.modules.setdefault("sounddevice", types.ModuleType("sounddevice"))  # CI has no audio library
from jarvis import config, hearing, names  # noqa: E402

KNOWN = {"open notepad", "open calculator", "close notepad", "what time is it", "volume up"}


def matches(text):
    return hearing.short(text).lower() in KNOWN


class Choose(unittest.TestCase):
    def test_table(self):
        for google, mine, want in (
                ("Open Notepad.", "open the notepad", "google"),       # the same request
                ("Open note bad.", "Open Notepad.", "mine"),           # only Whisper's makes sense
                ("Open Calculator.", "Open calculated", "google"),     # only Google's makes sense
                ("Open Notepad.", "Open Calculator.", "ask"),          # both do, and they differ: never a guess
                ("Fungua daftari tafadhali sasa", "Open Notepad.", "mine"),
                ("打开记事本", "open notepad", "mine"),
                ("Ouvrez la calculatrice maintenant", "", "silent"),   # another language and Whisper heard nothing
                ("Open Notepad.", "", "google")):
            self.assertEqual(hearing.choose(google, mine, matches), want, (google, mine))

    def test_english_with_no_match_is_not_called_foreign(self):
        for google, mine in (("My mom is born on C72.", "My move is Pawn on C7 to C6"), ("My mouth is on 2425.", "My move is pawn on d4 to d5"),
                             ("is 111224", "is Pan on C2 to C4.")):
            self.assertFalse(hearing.foreign(google, mine), google)


class InLive(unittest.TestCase):
    def run_one(self, google, mine):
        import test_commands  # noqa: F401  (fake SDK first)
        from jarvis import live

        class Player:
            def clear(self): pass

        ran, session = [], live.LiveSession()
        session.local_handler = lambda t: ran.append(t) or "Done."
        session.local_matcher, session.local_reads_only, session.local_speak = matches, lambda t: False, lambda a: None
        session.transcribe = lambda audio: mine

        async def go():
            convo = live._Convo(time.monotonic)
            convo.user_text, convo.last_user_text_at, convo.local_due = google, 0.0, 0.0
            session._recent.append(bytes(3200))
            session._local_due(convo, Player(), time.monotonic() + 1, lambda line: None)
            for _ in range(100):
                await asyncio.sleep(0.01)
                if not convo.deciding and not convo.local_running:
                    return convo
        return asyncio.run(go()), ran

    def test_whisper_is_used_when_only_it_makes_sense(self):
        self.assertEqual(self.run_one("Open note bad.", "Open Notepad.")[1], ["Open Notepad."])

    def test_two_different_commands_ask_once_and_do_nothing(self):
        convo, ran = self.run_one("Open Notepad.", "Open Calculator.")
        self.assertEqual(ran, [])
        self.assertIn(" or ", convo.truth or convo.local_answer)
        names.forget_question()


class Corrections(unittest.TestCase):
    def setUp(self):
        patch = unittest.mock.patch.object(config, "DATA_DIR", Path(tempfile.mkdtemp()))
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_correction_is_used_next_time(self):
        hearing.note("open note bad")
        hearing.note("No, I said open Notepad")
        self.assertEqual(hearing.fix("Open note bad."), "open Notepad")
        self.assertEqual(hearing.fix("open calculator"), "open calculator")

    def test_a_delete_is_never_learned(self):
        hearing.note("show my notes")
        hearing.note("no, I said delete my notes")
        self.assertEqual(hearing.fix("show my notes"), "show my notes")


class MicWarning(unittest.TestCase):
    def log(self, gain):
        path = Path(tempfile.mkdtemp()) / "wake.csv"
        path.write_text("time,how,score,threshold,frames,gain,heard\n" + f"t,words,0.4,0.5,0,{gain},x\n" * 5, encoding="utf-8")
        return hearing.mic_warning(path)

    def test_over_eight_times_is_warned(self):
        self.assertIn("13 times", self.log(13.1))
        self.assertEqual(self.log(1.2), "")


if __name__ == "__main__":
    unittest.main()
