"""29 December 15:54: "Close Jarvis app." He had just opened that window and called it a background process."""
import unittest
from unittest import mock

from jarvis import identity, result as res, winfocus
from jarvis.dashboard import actions

SNAPSHOT = {"data": {}}


class CloseOwnWindow(unittest.TestCase):
    def setUp(self):
        self.host = mock.Mock(**{"windows_of.return_value": []})
        self.shut = []
        patches = [mock.patch.object(actions, "_snapshot", return_value=SNAPSHOT), mock.patch.object(actions, "_running_app", return_value=None),
                   mock.patch.object(identity, "name", return_value="Jarvis"), mock.patch.object(actions.windowcmd, "_blocked", return_value=""),
                   mock.patch.object(actions.windowcmd, "shut", lambda handle: self.shut.append(handle) or True),
                   mock.patch.object(actions.CACHE, "get")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def windows(self, *found):
        patch = mock.patch.object(winfocus, "windows", return_value=list(found))
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_app_window_is_closed_and_nothing_else(self):
        self.windows((7, "Jarvis"), (8, "Jarvis - Windows PowerShell"))
        for said in ("Jarvis", "Jarvis.exe", "Jarvis app", "the Jarvis app"):
            self.shut.clear()
            self.assertIsNone(actions.check_close_window(self.host, said), said)
            done = res.of(actions.run_close(self.host, said))
            self.assertEqual((done.status, self.shut), (res.OK, [7]), said)
            self.assertIn("still here", done)

    def test_no_window_open_is_said_plainly(self):
        self.windows((8, "Jarvis - Windows PowerShell"))
        self.assertIn("window is not open", actions.check_close_window(self.host, "Jarvis"))


if __name__ == "__main__":
    unittest.main()
