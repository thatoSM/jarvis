"""MUSCLE MEMORY: what may be learned, how it is replayed and undone, and when it may start early."""
import concurrent.futures
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

sys.modules.setdefault("sounddevice", types.ModuleType("sounddevice"))  # CI has no audio library
from jarvis import config, muscle, request  # noqa: E402
from jarvis import result as res  # noqa: E402

RAW = [("open_app", {"app_name": "notepad"}, True), ("pc_look", {}, True), ("pc_type_window", {"window": "Notepad", "text": "study at six"}, True)]


class Base(unittest.TestCase):
    def setUp(self):
        patch = unittest.mock.patch.object(config, "DATA_DIR", Path(tempfile.mkdtemp()))
        patch.start()
        self.addCleanup(patch.stop)
        self.ran, self.broken = [], set()

    def tools(self):
        def make(name):
            def tool(**args):
                self.ran.append((name, args))
                return res.failed("gone", "not_found", say="It is not there.") if name in self.broken else res.ok("ok", "seen")
            return tool
        return {n: make(n) for n in muscle.STEPS}

    def learn(self, words="Make a note saying study at six.", raw=RAW):
        req = request.Request(words)
        req.results, req.raw = [("open_app", res.ok("ok", "seen"))], raw
        return muscle.learn(req)

    def trusted(self, **more):
        template = self.learn()
        jobs = muscle.load()
        jobs[template].update({"state": "trusted", **more})
        muscle.save(jobs)
        return template


class Learning(Base):
    def test_words_that_change_become_a_blank_and_no_positions_are_kept(self):
        template = self.learn()
        self.assertEqual(template, "make a note saying {text}")
        steps = muscle.load()[template]["steps"]
        self.assertEqual(steps[-1]["args"]["text"], "{text}")
        self.assertNotIn("study at six", muscle.path().read_text())
        self.assertEqual(muscle.match("make a note saying call mum")[2], "call mum")

    def test_what_is_never_learned(self):
        typed = ("pc_type_window", {"window": "Notepad", "text": "something you never said"}, True)
        send = ("pc_use", {"control": "Send"}, True)
        enter = ("pc_press", {"keys": "enter"}, True)
        failed = ("pc_press", {"keys": "ctrl+n"}, False)
        for extra in (typed, send, enter, failed, ("pc_click", {"x": 1, "y": 2}, True)):
            self.assertIsNone(muscle.compile_job("open notepad and do it", [RAW[0], extra]), extra)
        self.assertIsNone(muscle.compile_job("type my password hunter2", RAW))
        self.assertIsNone(muscle.compile_job("open notepad", [RAW[0]]))  # one step is not a job
        req = request.Request("open notepad and type study at six")
        req.asked, req.results, req.raw = True, [("open_app", res.ok("ok", "seen"))], RAW
        self.assertIsNone(muscle.learn(req))

    def test_a_click_is_kept_by_the_controls_name(self):
        request.clicked_on("File")
        self.assertEqual(request._named("pc_click", {"x": 5, "y": 6}), ("pc_use", {"control": "File", "text": ""}))


class Replaying(Base):
    def test_a_good_replay_makes_it_trusted_and_a_changed_screen_breaks_it(self):
        template = self.learn()
        self.assertEqual(str(muscle.replay(template, "call mum", self.tools())), "Done.")
        self.assertEqual(self.ran[-1], ("pc_type_window", {"window": "Notepad", "text": "call mum"}))
        self.assertEqual(muscle.load()[template]["state"], "trusted")
        self.broken = {"pc_type_window"}
        self.assertEqual(muscle.replay(template, "x", self.tools()).status, res.PARTIAL)
        self.assertEqual(muscle.load()[template]["state"], "broken")
        self.assertIsNone(muscle.match("make a note saying x"))

    def test_nothing_done_means_the_slow_way(self):
        template = self.learn()
        self.broken = {"open_app"}
        self.assertIsNone(muscle.replay(template, "x", self.tools()))


class UndoAndEarly(Base):
    def words(self):
        raw = [("pc_press", {"keys": "ctrl+n"}, True), ("pc_type_window", {"window": "Notepad", "text": "hi"}, True)]
        template = "start a fresh shopping page"
        muscle.save({template: {"steps": [{"tool": n, "args": a} for n, a, _ in raw], "state": "trusted", "undo_tested": True}})
        return template

    def test_early_needs_a_tested_undo(self):
        template = self.words()
        self.assertEqual(muscle.early("start a fresh"), template)
        self.assertIsNone(muscle.early("start a"))  # too few words to know
        jobs = muscle.load()
        jobs[template]["undo_tested"] = False
        muscle.save(jobs)
        self.assertIsNone(muscle.early("start a fresh"))

    def test_an_undo_that_closes_a_window_is_not_clean(self):
        template = self.words()
        shown = iter([["Notepad"], []])
        with unittest.mock.patch.object(muscle, "open_windows", lambda: next(shown)):
            muscle.replay(template, "", self.tools())
            self.assertFalse(muscle.undo(template, self.tools()))
        self.assertIsNone(muscle.early("start a fresh"))

    def test_a_changed_ending_undoes_first_and_a_failed_undo_ends_early_start(self):
        template = self.words()
        done = concurrent.futures.Future()
        done.set_result(res.ok("Done.", "ran"))
        with unittest.mock.patch.object(muscle, "_tools", self.tools):
            self.assertEqual(muscle.settle(template, done, "start a fresh browser", lambda w: "other"), "other")
            self.assertEqual([a["keys"] for _n, a in self.ran], ["ctrl+z", "ctrl+w"])
            self.broken = {"pc_press"}
            self.assertEqual(muscle.settle(template, done, "something else", lambda w: "other").status, res.FAILED)
        self.assertIsNone(muscle.early("start a fresh"))


if __name__ == "__main__":
    unittest.main()
