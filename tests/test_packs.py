"""The online-only default, the Offline pack and the Storage page. Every file here is a made-up one in a temp folder."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis import config, offline, packs


def fake_file(path: Path, n: int = 10):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * n)


class Disk(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        env = mock.patch.dict(os.environ, {"HF_HUB_CACHE": str(self.home / "hf"), "OLLAMA_MODELS": str(self.home / "ollama"),
                                           "UV_CACHE_DIR": str(self.home / "uv")})
        env.start()
        self.addCleanup(env.stop)
        for target, name, value in ((config, "DATA_DIR", self.home / "data"), (config, "ROOT", self.home / "root"),
                                    (config, "VOICES_DIR", self.home / "voices"), (config, "SPEAKER_MODEL", self.home / "speaker.onnx"),
                                    (packs, "_site", lambda: self.home / "site"), (packs, "_wake_files", lambda: [])):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def whisper(self, name, n=10):
        fake_file(packs.whisper_folder(name) / "snapshots" / "a" / "model.bin", n)

    def ollama(self, model, n=1000):
        fake_file(packs._manifest(model))
        packs._manifest(model).write_text(json.dumps({"layers": [{"size": n}], "config": {"size": 5}}))

    def test_a_new_pc_wants_only_the_default(self):
        self.assertFalse(packs.wants_offline())
        self.assertIsNone(packs.choice())

    def test_a_pc_that_already_has_the_big_files_keeps_them(self):
        self.whisper(packs.BIG_WHISPER)
        self.assertTrue(packs.wants_offline())
        packs.main(["online"])  # a plain setup run must not undo that
        self.assertTrue(packs.choice())
        self.assertTrue(packs.whisper_cached(packs.BIG_WHISPER))

    def test_offline_promise_only_when_the_pack_was_not_refused(self):
        self.assertEqual(offline.spoken_offline(), offline.SPOKEN_OFFLINE)
        packs.set_choice(False)
        self.assertEqual(offline.spoken_offline(), offline.NO_PACK)

    def test_storage_lists_sizes_and_what_the_pack_would_add(self):
        self.whisper(packs.SMALL_WHISPER, 100)
        self.ollama("qwen3.5:4b", 2000)
        with mock.patch.object(packs, "has_nvidia_gpu", return_value=True):
            found = packs.storage()
        rows = {r["key"]: r for r in found["rows"]}
        self.assertEqual((rows["whisper_small"]["bytes"], rows["qwen"]["bytes"]), (100, 2005))
        self.assertTrue(rows["qwen"]["removable"])
        self.assertFalse(rows["whisper_big"]["installed"])
        self.assertIn("1.6 GB", rows["whisper_big"]["size"])
        self.assertNotIn(packs.PARTS["qwen"][0], [name for name, _ in found["add"]])
        self.assertNotIn("llama", rows)  # an extra you do not have is not listed

    def test_remove_deletes_that_part_only(self):
        self.whisper(packs.SMALL_WHISPER)
        self.whisper(packs.BIG_WHISPER)
        self.assertEqual(packs.remove("whisper_big"), "")
        self.assertFalse(packs.whisper_cached(packs.BIG_WHISPER))
        self.assertTrue(packs.whisper_cached(packs.SMALL_WHISPER))

    @unittest.skipIf(os.name == "nt", "making links needs developer mode on Windows")
    def test_a_model_kept_in_the_shared_store_is_measured_and_removed(self):
        hub = packs._hf_hub()

        def linked(name, blob, n):
            fake_file(hub / "shared" / blob, n)
            here = packs.whisper_folder(name) / "snapshots" / "a" / "model.bin"
            here.parent.mkdir(parents=True)
            here.symlink_to(hub / "shared" / blob)

        linked(packs.SMALL_WHISPER, "one", 500)
        linked(packs.BIG_WHISPER, "two", 900)
        self.assertEqual(packs.size("whisper_big"), 900)
        self.assertEqual(packs.remove("whisper_big"), "")
        self.assertFalse((hub / "shared" / "two").exists())
        self.assertEqual(packs.size("whisper_small"), 500)

    def test_packages_and_unknown_parts_are_never_removed(self):
        for key in ("packages", "../..", "nothing"):
            self.assertIn("cannot be removed", packs.remove(key))

    def test_install_says_each_size_before_it_downloads_and_goes_on_after_a_failure(self):
        said, order = [], []

        def big():
            order.append(list(said))
            self.whisper(packs.BIG_WHISPER)
            return True

        with mock.patch.object(packs, "has_nvidia_gpu", return_value=True), mock.patch.object(packs, "_pip", return_value=False), \
                mock.patch.object(packs, "_download_whisper", big), mock.patch.object(packs, "_download_encyclopedia", return_value=True), \
                mock.patch.object(packs, "ollama_exe", return_value=None), mock.patch.object(packs.shutil, "disk_usage") as disk:
            disk.return_value.free = 100e9
            self.assertEqual(packs.install(say=said.append), 1)
        self.assertIn("about 1.6 GB", order[0][-1])  # printed before the download began
        self.assertIn("install Ollama first", said[-1])
        self.assertTrue(packs.choice())

    def test_install_pulls_the_local_model_you_picked(self):
        pulled = []
        with mock.patch.object(config, "OLLAMA_MODEL", "llama3.2:3b"), mock.patch.object(packs, "has_nvidia_gpu", return_value=False), \
                mock.patch.object(packs, "_run", lambda command: pulled.append(command[-1]) or True), \
                mock.patch.object(packs, "ollama_exe", return_value="ollama"), mock.patch.object(packs, "_download_encyclopedia", return_value=True), \
                mock.patch.object(packs.shutil, "disk_usage") as disk:
            disk.return_value.free = 100e9
            self.assertEqual(packs.install(say=lambda _line: None), 0)
        self.assertEqual(pulled, ["llama3.2:3b", "nomic-embed-text"])


if __name__ == "__main__":
    unittest.main()
