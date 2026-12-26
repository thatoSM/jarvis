"""The PC helper (Windows-MCP) dies: restart it ONCE, repeat only looks.
Uses the real MCP client against the fake server in tests/fake_windows_mcp.py."""
import os
import sys
import tempfile
import unittest

from jarvis import pcmcp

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


if __name__ == "__main__":
    unittest.main()
