"""The PC helper (Windows-MCP) dies: restart it ONCE, repeat only looks, and hide its console window (jarvis/winhide.py).
Uses the real MCP client against the fake server in tests/fake_windows_mcp.py."""
import os
import sys
import tempfile
import unittest

from jarvis import pcmcp, winhide

SERVER = os.path.join(os.path.dirname(__file__), "fake_windows_mcp.py")


def make_client(**env):
    tmp = tempfile.mkdtemp()
    env = {"FAKE_MCP_LOG": os.path.join(tmp, "calls.jsonl"), "FAKE_MCP_SCREEN": "screen", **env}
    for k, v in list(env.items()):
        if v == "<marker>":
            env[k] = os.path.join(tmp, "marker")
    client = pcmcp.McpClient(command=[sys.executable, SERVER], env=env)
    return client


class RestartTests(unittest.TestCase):
    def test_a_look_is_repeated_after_the_helper_restarts(self):
        client = make_client(FAKE_MCP_DIE_ONCE="<marker>")
        self.addCleanup(client.close)
        client.start()
        self.assertEqual(client.call("Snapshot", {"use_dom": True}), "screen")  # died on the first call, came back, answered
        self.assertEqual(client.auto_restarts, 0)  # reset by the success

    def test_an_action_is_not_repeated_but_the_helper_comes_back(self):
        client = make_client(FAKE_MCP_DIE_ONCE="<marker>")
        self.addCleanup(client.close)
        client.start()
        with self.assertRaises(pcmcp.PcError) as ctx:
            client.call("Click", {"loc": [1, 1]})
        self.assertIn("restarted", str(ctx.exception))
        self.assertIn("look at the screen", str(ctx.exception))
        self.assertEqual(client.call("Snapshot", {}), "screen")  # the helper is back

    def test_never_a_restart_loop(self):
        client = make_client(FAKE_MCP_ALWAYS_DIE="1")
        self.addCleanup(client.close)
        client.start()
        with self.assertRaises(pcmcp.PcError):
            client.call("Snapshot", {})
        self.assertEqual(client.auto_restarts, 1)  # one restart was tried, then it gave up

    def test_a_failed_first_start_is_not_treated_as_a_crash(self):
        client = pcmcp.McpClient(command=[sys.executable, "-c", "import sys; sys.exit(3)"])
        self.assertFalse(client._died())
        with self.assertRaises(pcmcp.PcError):
            client.call("Snapshot", {})
        self.assertEqual(client.auto_restarts, 0)


class HideTests(unittest.TestCase):
    def test_descendants_walks_the_tree(self):
        parents = {2: 1, 3: 2, 4: 3, 9: 8}
        self.assertEqual(winhide.descendants(parents, 2), {2, 3, 4})
        self.assertEqual(winhide.descendants({1: 2, 2: 1}, 1), {1, 2})  # a loop cannot hang it

    def test_only_console_windows_of_the_helper_tree_are_hidden(self):
        hidden, t = [], [0.0]
        windows = [
            (10, 3, "ConsoleWindowClass", True),   # helper's console: hide
            (11, 4, "Chrome_WidgetWin_1", True),  # a browser the helper started: never
            (12, 9, "ConsoleWindowClass", True),   # someone else's console: never
            (13, 3, "ConsoleWindowClass", False),  # already hidden
        ]

        def sleep(s):
            t[0] += s

        count = winhide.hide_loop(lambda: {3: 2, 4: 3, 9: 8}, lambda: windows, hidden.append, root=2, seconds=1.0, poll=0.5,
                                  sleep=sleep, clock=lambda: t[0])
        self.assertEqual(hidden, [10])  # once, not on every poll
        self.assertEqual(count, 1)

    def test_a_crash_while_hiding_never_escapes(self):
        t = [0.0]

        def boom():
            raise OSError("no windows")

        winhide.hide_loop(boom, boom, lambda h: None, root=1, seconds=0.5, poll=0.5, sleep=lambda s: t.__setitem__(0, t[0] + 0.5), clock=lambda: t[0])

    def test_does_nothing_off_windows(self):
        if os.name != "nt":
            self.assertIsNone(winhide.hide_helper_console())


if __name__ == "__main__":
    unittest.main()
