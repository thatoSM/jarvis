"""Find a file by its name and open it: names only, secret files stay out of sight, programs are never started."""
import itertools
import os
import random
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jarvis import winfocus
from jarvis.tools import files

DAY = 86400


class FileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.started, self.titles = [], []
        for target, name, value in ((files.Path, "home", lambda: self.root), (winfocus, "windows", lambda: list(enumerate(self.titles)))):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(os, "startfile", self.start, create=True)
        p.start()
        self.addCleanup(p.stop)

    def start(self, path):
        self.started.append(os.path.relpath(path, self.root).replace("\\", "/"))
        self.titles.append(f"{Path(path).stem} - Viewer")

    def put(self, path, days_ago=10.0):
        f = self.root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
        os.utime(f, (time.time() - days_ago * DAY,) * 2)

    def test_part_of_the_name_or_folder_is_enough_and_the_newest_comes_first(self):
        self.put("Documents/Uni/Physics Notes week 1.docx", 9)
        self.put("Documents/Uni/PhysicsNotes_week2.docx", 2)
        self.put("Documents/Shopping.txt")
        found = files.find_file("physics notes")
        self.assertEqual(found.status, "ok")
        self.assertIn("2 files", found.say)
        self.assertNotIn("Shopping", found)
        self.assertIn("Physics Notes week 1.docx in Documents", files.find_file("uni week 1"))

    def test_the_file_from_yesterday(self):
        self.put("Desktop/essay.docx", 0.8)
        self.put("Desktop/old essay.docx", 40)
        found = files.find_file(days=1)
        self.assertIn("essay.docx", found)
        self.assertNotIn("old essay", found)

    def test_opens_the_one_it_is_sure_of_and_says_so_only_with_its_window(self):
        self.put("Documents/report.docx")
        self.put("Documents/report draft.docx")
        self.assertEqual(files.open_file("report").status, "ok")  # the whole name beats part of a name
        self.assertEqual(self.started, ["Documents/report.docx"])
        with mock.patch.object(os, "startfile", lambda p: None), mock.patch.object(files, "_came_up", return_value=False):
            self.assertEqual(files.open_file("report").status, "unconfirmed")

    def test_asks_when_several_fit_and_the_folder_settles_it(self):
        self.put("Documents/budget.xlsx")
        self.put("Downloads/budget.xlsx")
        self.assertEqual(files.open_file("budget").status, "asked")
        self.assertEqual(self.started, [])
        self.assertEqual(files.open_file("budget xlsx in Downloads").status, "ok")
        self.assertEqual(self.started, ["Downloads/budget.xlsx"])

    def test_secret_files_are_not_there(self):
        for name in (".env", "prod.env", "passwords.txt", "id_rsa", "server.pem", "api keys.docx"):
            self.put("Documents/" + name)
            stem = name.strip(".")
            self.assertNotEqual(files.open_file(stem).status, "ok", name)
        self.assertEqual(files.find_file("").status, "failed")
        self.assertEqual(self.started, [])

    def test_a_program_is_never_started(self):
        for ext in sorted(files._RUNS):
            self.put(f"Downloads/setup{ext}")
            self.assertEqual(files.open_file(f"setup{ext}").reason, "runs_a_program", ext)
            os.remove(self.root / f"Downloads/setup{ext}")
        self.assertEqual(self.started, [])

    def test_generated_names_said_in_generated_ways(self):
        rng = random.Random(7)
        kinds = itertools.product(("tax", "holiday", "chess", "song", "invoice", "lesson"), ("2024", "final", "photos", "plan"), (".pdf", ".jpg", ".mp3", ".docx"))
        joins = (" ", "_", "-", ".", "")
        names = [a + rng.choice(joins) + b + ext for a, b, ext in kinds]
        for i, name in enumerate(names):
            self.put(f"Documents/{i % 7}/{name}", i)
        for name in names:
            a = next(w for w in ("tax", "holiday", "chess", "song", "invoice", "lesson") if name.startswith(w))
            b = next(w for w in ("2024", "final", "photos", "plan") if w in name)
            ext = name.rsplit(".", 1)[1]
            for said in (f"{a} {b} {ext}", f"my {b.upper()} {a} {ext} file", name):
                self.started.clear()
                self.titles.clear()
                self.assertEqual(files.open_file(said).status, "ok", said)
                self.assertTrue(self.started[0].endswith("/" + name), (said, self.started))

    def test_a_huge_disk_does_not_keep_you_waiting(self):
        for i in range(30):
            self.put(f"d{i}/f.txt")
        ticks = itertools.count()
        found, everything = files.walk(self.root, seconds=10, clock=lambda: next(ticks))
        self.assertFalse(everything)
        self.assertLess(len(found), 30)
        with mock.patch.object(files, "walk", return_value=([], False)):
            self.assertIn("did not get through", files.find_file("x"))


if __name__ == "__main__":
    unittest.main()
