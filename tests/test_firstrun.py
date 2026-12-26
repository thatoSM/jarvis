"""The guided setup, with made-up answers: no microphone, key, internet or Windows needed.
The real install on a clean Windows machine is .github/workflows/first-run.yml."""
import contextlib
import io
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import config, firstrun, identity, micpick, persona

KEY = "made-up-key-1234567890"


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        data = self.root / "data"
        for target, name, value in ((config, "ROOT", self.root), (config, "DATA_DIR", data), (config, "GEMINI_API_KEY", ""),
                                    (config, "USER_NAME", ""), (config, "MIC_DEVICE", ""), (config, "SPEAKER_PRINT", data / "voiceprint.npz"),
                                    (micpick, "CHOICE", data / "mic.json")):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        env = mock.patch.dict("os.environ")
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(identity.reload)
        identity.reload()
        self.env = self.root / ".env"

    def quietly(self, call, *args, **kw):
        self.shown = io.StringIO()
        with contextlib.redirect_stdout(self.shown):
            return call(*args, **kw)


class TheEnvFile(Base):
    def test_only_the_one_line_changes(self):
        self.env.write_bytes(b"\xef\xbb\xbfGEMINI_API_KEY=\r\n# JARVIS_USER_NAME=Sam\r\nFOLLOWUP_SECONDS=12  # mine\r\n")
        firstrun.set_env("GEMINI_API_KEY", KEY)
        firstrun.set_env("JARVIS_USER_NAME", "Zoë")
        self.assertEqual(self.env.read_bytes(), b"\xef\xbb\xbfGEMINI_API_KEY=" + KEY.encode() +
                         b"\r\n# JARVIS_USER_NAME=Sam\r\nFOLLOWUP_SECONDS=12  # mine\r\nJARVIS_USER_NAME=" + "Zoë".encode() + b"\r\n")

    def test_a_last_line_without_an_end_is_not_glued_to_the_new_one(self):
        self.env.write_text("LIVE=1")
        firstrun.set_env("JARVIS_USER_NAME", "Sam")
        self.assertEqual(self.env.read_text(), "LIVE=1\nJARVIS_USER_NAME=Sam\n")

    def test_the_temporary_copy_can_never_be_committed(self):
        ignored = (Path(firstrun.__file__).parent.parent / ".gitignore").read_text().splitlines()
        self.assertIn(".env.*", ignored)
        self.assertEqual([p.name for p in self.root.glob(".env*")], [])


class TheKey(Base):
    def go(self, answers, results):
        checks = mock.Mock(side_effect=results)
        self.quietly(firstrun.key_step, firstrun.Asker(answers), check=checks)

    def test_a_good_key_is_saved_and_never_shown(self):
        self.go([KEY], ["ok"])
        self.assertEqual(self.env.read_text(), f"GEMINI_API_KEY={KEY}\n")
        self.assertNotIn(KEY, self.shown.getvalue())

    def test_a_refused_key_is_not_saved(self):
        self.go([KEY, ""], ["refused"])
        self.assertFalse(self.env.exists())
        self.assertNotIn(KEY, self.shown.getvalue())

    def test_a_key_that_cannot_be_checked_is_saved_and_says_so(self):
        self.go([KEY], ["unknown"])
        self.assertIn(KEY, self.env.read_text())
        self.assertIn("could not be checked", self.shown.getvalue())

    def test_the_whole_line_from_a_web_page_is_not_taken_as_a_key(self):
        self.go([f"GEMINI_API_KEY={KEY}", f'"{KEY}"', ""], [])
        self.assertFalse(self.env.exists())

    def test_what_google_says_decides(self):
        class Refused(Exception):
            code = 400
        os.environ.pop("JARVIS_SKIP_MODEL_CHECK", None)
        for error, expected in ((Refused(), "refused"), (OSError("no internet"), "unknown")):
            client = mock.Mock()
            client.models.list.side_effect = error
            with mock.patch("google.genai.Client", return_value=client):
                self.assertEqual(firstrun.check_key(KEY), expected)

    def test_ctrl_v_in_a_window_that_does_not_paste(self):
        with mock.patch("sys.stdin.isatty", return_value=True, create=True), mock.patch("getpass.getpass", return_value="\x16"), \
                mock.patch.object(firstrun, "clipboard", return_value=KEY + "\n"):
            self.assertEqual(firstrun.Asker().secret("Paste"), KEY)


    def test_the_client_is_still_open_when_it_asks(self):
        """The real library closes a client that nobody holds; every key then looked "not checked"."""
        os.environ.pop("JARVIS_SKIP_MODEL_CHECK", None)
        closed = []

        class Client:
            def __init__(self, api_key):
                self.models = Models()

            def __del__(self):
                closed.append(1)

        class Models:
            def list(self):
                return iter(["m"]) if not closed else self.fail()

            def fail(self):
                raise RuntimeError("closed")
        with mock.patch("google.genai.Client", Client):
            self.assertEqual(firstrun.check_key(KEY), "ok")


class TheGuide(Base):
    def guide(self, answers, again=False, run=None, mic=True):
        self.run_module = run or mock.Mock(return_value=0)
        say, choose = mock.Mock(return_value=""), mock.Mock(return_value="")
        self.choose = choose
        steps = {"mic_step": lambda ask: real_mic(ask, self.run_module), "enrol_step": lambda ask: real_enrol(ask, self.run_module, lambda: mic),
                 "key_step": lambda ask: real_key(ask, check=lambda k: "ok")}
        real_mic, real_enrol, real_key = firstrun.mic_step, firstrun.enrol_step, firstrun.key_step
        with mock.patch.multiple(firstrun, **steps), mock.patch.object(persona, "say", say), mock.patch.object(persona, "choose_voice", choose):
            return self.quietly(firstrun.guide, firstrun.Asker(answers), again=again)

    def test_a_new_user_answers_everything(self):
        self.guide([KEY, "Sam", "y", "Athena", "4", "y", "y"])
        self.assertEqual(self.env.read_text(), f"GEMINI_API_KEY={KEY}\nJARVIS_USER_NAME=Sam\n")
        self.assertEqual(identity.name(), "Athena")
        self.choose.assert_called_once_with("Charon")
        self.assertEqual([c.args[0] for c in self.run_module.call_args_list], ["jarvis.micpick", "jarvis.enrol"])
        self.assertNotIn(KEY, self.shown.getvalue())

    def test_enter_all_the_way_changes_no_setting(self):
        self.guide(["", "", "n", "", "", "n"])
        self.assertFalse(self.env.exists())
        self.assertEqual(identity.name(), "Jarvis")
        self.run_module.assert_not_called()
        self.assertFalse(identity.first_start())  # the app does not ask the same again

    def existing(self):
        self.env.write_text("GEMINI_API_KEY=theirs\nJARVIS_USER_NAME=Sam\nWAKE_THRESHOLD=0.4\n")
        config.DATA_DIR.mkdir()
        config.SPEAKER_PRINT.write_bytes(b"their voice")
        (config.DATA_DIR / "jarvis.db").write_bytes(b"their notes")
        micpick.save_choice("Their mic")
        identity.save(new_name="Orion", new_voice="Puck", offline="en_GB-alan-medium")
        config.GEMINI_API_KEY, config.USER_NAME = "theirs", "Sam"

    def everything(self):
        return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_running_setup_again_asks_nothing_and_keeps_everything(self):
        self.existing()
        before = self.everything()
        self.guide(["WRONG"] * 20)
        self.assertEqual(self.everything(), before)
        self.run_module.assert_not_called()
        self.assertNotIn("theirs", self.shown.getvalue())

    def test_the_guide_on_request_keeps_what_you_do_not_change(self):
        self.existing()
        before = self.everything()
        self.guide([], again=True)
        self.assertEqual(self.everything(), before)
        self.guide(["n", "y", "Alex"], again=True)
        self.assertEqual(self.env.read_text(), "GEMINI_API_KEY=theirs\nJARVIS_USER_NAME=Alex\nWAKE_THRESHOLD=0.4\n")

    def test_someone_who_used_him_before_is_not_asked_for_a_new_name(self):
        config.DATA_DIR.mkdir()
        (config.DATA_DIR / "jarvis.db").write_bytes(b"x")
        self.guide(["", "", "n", "n"])
        self.assertNotIn("Another name?", self.shown.getvalue())

    def test_no_microphone_does_not_stop_the_rest(self):
        self.guide(["", "", "y", "n", "Athena"], run=mock.Mock(return_value=1), mic=False)
        self.assertEqual(identity.name(), "Athena")
        self.assertIn("no microphone", self.shown.getvalue())

    def test_one_broken_step_does_not_stop_the_rest(self):
        self.guide(["", "", "y", "Athena"], run=mock.Mock(side_effect=OSError("x")))
        self.assertEqual(identity.name(), "Athena")
        self.assertIn("did not work (OSError)", self.shown.getvalue())

    def test_a_weak_name_is_used_only_after_a_yes(self):
        self.guide(["", "", "n", "Bo", "n", "Athena"])
        self.assertEqual(identity.name(), "Athena")


class Offline(Base):
    def go(self, hears, chat, pack):
        with mock.patch("jarvis.packs.wants_offline", return_value=pack), mock.patch("jarvis.packs.has_nvidia_gpu", return_value=False):
            return self.quietly(firstrun.offline_check, hears, chat)

    def test_the_result_is_what_really_happened(self):
        never = mock.Mock(side_effect=AssertionError)
        self.assertEqual(self.go(lambda: True, never, pack=False), 0)
        self.assertIn("Offline chat: not installed", self.shown.getvalue())
        self.assertEqual(self.go(lambda: False, never, pack=False), 1)
        self.assertEqual(self.go(lambda: True, lambda: True, pack=True), 0)
        self.assertEqual(self.go(lambda: True, mock.Mock(side_effect=OSError("off")), pack=True), 1)

    def test_the_internet_is_blocked_during_the_check_and_back_after_it(self):
        import socket
        real = socket.create_connection

        def reaches_out():
            socket.create_connection(("example.com", 443), timeout=1)
            return True
        self.assertEqual(self.go(reaches_out, None, pack=False), 1)
        self.assertIn("blocked", self.shown.getvalue())
        self.assertIs(socket.create_connection, real)


class NothingOfOnePerson(unittest.TestCase):
    def test_no_home_folder_or_key_in_the_code(self):
        root = Path(firstrun.__file__).parent.parent
        personal = re.compile(r"[A-Z]:[\\/]+Users[\\/]+(?!Public\b|<|\{|you\b|name\b)\w|\bAIza[\w-]{30,}|\bAQ\.[\w-]{30,}|sebokeng|Ryzen 5 PC", re.I)
        found = [f"{p.relative_to(root)}: {m.group()[:12]}" for p in [*root.glob("*.ps1"), root / ".env.example", *(root / "jarvis").rglob("*.py")]
                 if (m := personal.search(p.read_text(encoding="utf-8")))]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
