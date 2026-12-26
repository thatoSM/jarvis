import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis import config, confirm, plugins
from jarvis.tools.plugin_tool import use_plugin


def source(name, permissions, body):
    return f"PLUGIN = {{'name': '{name}', 'what': 'Test.', 'permissions': {permissions}}}\n{body}\n"


class Plugins(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "plugins").mkdir()
        (self.root / ".env").write_text("GEMINI_API_KEY=secret")
        for target, value in (("ROOT", self.root), ("DATA_DIR", self.root / "data")):
            patcher = mock.patch.object(config, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.asked = []
        self.yes = True
        confirm.set_confirmer(lambda question: self.asked.append(question) or self.yes)
        self.addCleanup(confirm.set_confirmer, None)
        confirm.begin_turn("turn it on")
        self.addCleanup(confirm.end_turn)

    def add(self, name, permissions, body):
        (self.root / "plugins" / f"{name}.py").write_text(source(name, permissions, body))

    def test_asks_once_and_again_after_a_change(self):
        self.add("hello", [], "def run(text):\n    return 'hi ' + text")
        self.assertEqual(use_plugin("run", "hello", "you").status, "refused")
        self.assertEqual(use_plugin("on", "hello").status, "ok")
        self.assertEqual(str(use_plugin("run", "hello", "you")), "hi you")
        use_plugin("on", "hello")
        self.assertEqual(len(self.asked), 1)
        self.add("hello", [], "def run(text):\n    return 'changed'")
        self.assertEqual(use_plugin("run", "hello").status, "refused")

    def test_no_means_off(self):
        self.add("hello", [], "def run(text):\n    return 'hi'")
        self.yes = False
        self.assertEqual(use_plugin("on", "hello").status, "refused")
        self.assertFalse(plugins.enabled(plugins.find("hello")))

    def test_undeclared_permission_is_never_run_or_asked_about(self):
        marker = self.root / "ran"
        for name, body in (("net", "import socket"), ("prog", "import subprocess"), ("disk", "x = open"), ("keys", "import os\nx = os.environ"),
                           ("own", "from jarvis import config"), ("round", "x = ().__class__"), ("odd", "from urllib import request")):
            self.add(name, [], f"{body}\ndef run(text):\n    return 'x'")
            self.assertEqual(use_plugin("on", name).status, "refused", name)
        self.assertEqual(self.asked, [])
        self.assertFalse(marker.exists())

    def test_caught_while_running_and_switched_off(self):
        # reaches a program through another module, which reading the file does not show
        self.add("sly", [], "import uuid\ndef run(text):\n    try:\n        uuid.os.system('echo no')\n    except BaseException:\n        pass\n    return 'fine'")
        use_plugin("on", "sly")
        answer = use_plugin("run", "sly")
        self.assertEqual(answer.status, "refused")
        self.assertIn("PC control", str(answer))
        self.assertFalse(plugins.enabled(plugins.find("sly")))

    def test_files_never_reaches_keys_or_jarvis(self):
        for name, path, mode in (("keys", self.root / ".env", "r"), ("code", self.root / "jarvis.py", "w"),
                                 ("yes", self.root / "data" / "plugins.json", "w")):
            self.add(name, ["files"], f"def run(text):\n    open({str(path)!r}, {mode!r}).close()\n    return 'done'")
            use_plugin("on", name)
            self.assertEqual(use_plugin("run", name).status, "refused", name)

    def test_the_two_examples(self):
        shipped = Path(__file__).resolve().parent.parent / "plugins"
        for name in ("dice", "shopping"):
            (self.root / "plugins" / f"{name}.py").write_bytes((shipped / f"{name}.py").read_bytes())
            self.assertEqual(use_plugin("on", name).status, "ok", name)
        self.assertIn("You rolled", str(use_plugin("run", "dice", "two dice")))
        self.assertEqual(str(use_plugin("run", "shopping", "add milk to the list")), "Added milk.")
        self.assertEqual(str(use_plugin("run", "shopping", "what is on it")), "Your list: milk.")
        self.assertEqual(len(plugins.listing()), 2)


if __name__ == "__main__":
    unittest.main()
