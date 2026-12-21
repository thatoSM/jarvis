"""Jarvis runs under pythonw, so every child program opens a black console window unless creationflags=NO_WINDOW is passed.
This test reads the source (no Windows needed) and fails if any subprocess call in jarvis/ forgets it."""
import ast
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CALLS = {"run", "Popen", "call", "check_call", "check_output"}


def subprocess_calls(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in CALLS:
            owner = node.func.value
            if isinstance(owner, ast.Name) and owner.id == "subprocess":
                yield node


class NoConsoleFlashTests(unittest.TestCase):
    def test_every_subprocess_call_has_creationflags(self):
        missing, seen = [], 0
        for path in sorted((ROOT / "jarvis").rglob("*.py")):
            for call in subprocess_calls(ast.parse(path.read_text(encoding="utf-8"))):
                seen += 1
                if "creationflags" not in {k.arg for k in call.keywords}:
                    missing.append(f"{path.relative_to(ROOT)}:{call.lineno}")
        self.assertGreater(seen, 5, "the scan found no subprocess calls: is it looking in the right place?")
        self.assertEqual(missing, [], "subprocess call without creationflags=NO_WINDOW (a black console flashes on Windows)")

    def test_codewatch_default_popen_is_a_real_call_checked_by_hand(self):
        # codewatch passes subprocess.Popen as a default argument, so the scan above cannot see it: check the call itself.
        text = (ROOT / "jarvis" / "codewatch.py").read_text(encoding="utf-8")
        self.assertIn('"jarvis", *argv], creationflags=NO_WINDOW)', text)

    def test_flag_is_zero_off_windows(self):
        import os
        from jarvis import winproc
        self.assertEqual(winproc.NO_WINDOW, 0x08000000 if os.name == "nt" else 0)


if __name__ == "__main__":
    unittest.main()
