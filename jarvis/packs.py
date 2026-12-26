r"""What Jarvis downloads, how big each part is, and how to add or remove it.

The default install is online-only: Gemini, the wake word and the small Whisper model. The "Offline pack" (graphics card
files, the big Whisper model, local Ollama models and the encyclopedia) is only downloaded when you ask for it:

  .\setup.ps1 -Offline                      or the button on the app's Storage page
  .\venv\Scripts\python.exe -m jarvis.packs         lists every part with its size

What is used is decided by what is on disk, so a PC that already has the big files keeps using them.
Only the standard library is imported at the top: setup.ps1 runs this before any package is installed."""
import importlib.util
from importlib import metadata
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import urllib.request
from pathlib import Path

from .winproc import NO_WINDOW

ROOT = Path(__file__).resolve().parent.parent
SMALL_WHISPER, BIG_WHISPER = "small.en", "large-v3-turbo"
_REPOS = {BIG_WHISPER: "mobiuslabsgmbh/faster-whisper-large-v3-turbo"}  # the others are Systran/faster-whisper-<name>
OLLAMA_MODELS = ("qwen3.5:4b", "nomic-embed-text")
CUDA_PACKAGES = ("nvidia-cublas-cu12", "nvidia-cudnn-cu12")

# key: (name, pack, about how many GB it downloads, what it is for, what happens if removed)
PARTS = {
    "packages": ("Python packages", "default", 0.9, "Jarvis itself", ""),
    "whisper_small": (f"Whisper {SMALL_WHISPER}", "default", 0.48, "hears you when Gemini Live is not used", "it downloads again the next time Jarvis needs it"),
    "captions": ("Whisper tiny.en", "default", 0.08, "live subtitles while you talk", "it downloads again if captions are on"),
    "voice": ("Piper voice", "default", 0.06, "his offline voice", "run setup again to get it back"),
    "wake": ("Wake word", "default", 0.01, "hears 'hey jarvis'", "it downloads again at the next start"),
    "speaker": ("Speaker model", "default", 0.03, "answers only your voice", "the voice lock is off until setup runs again"),
    "pc_control": ("PC control helper", "default", 0.45, "clicks and typing (uv's download folder)", "it downloads again at the next PC task; other uv programs re-download too"),
    "cuda": ("Graphics card files (CUDA)", "offline", 2.0, "runs the big Whisper model on an NVIDIA card", "the small Whisper model is used, on the processor"),
    "whisper_big": (f"Whisper {BIG_WHISPER}", "offline", 1.6, "more accurate hearing without Gemini", "the small Whisper model is used"),
    "qwen": ("Local model qwen3.5:4b", "offline", 3.4, "answers with no internet", "no chat without internet"),
    "embed": ("Notes search model", "offline", 0.27, "searches your notes by meaning with no internet", "notes are searched by words"),
    "encyclopedia": ("Encyclopedia", "offline", 1.1, "Simple English Wikipedia with no internet", "facts come from the model's memory"),
    "llama": ("Local model llama3.2:3b", "extra", 2.0, "the older, smaller offline model", "qwen3.5:4b answers"),
    "kokoro": ("Kokoro voice", "extra", 0.33, "optional second voice", "Piper speaks instead"),
    "chess": ("Stockfish", "extra", 0.1, "the chess coach's engine", "run chess-setup to get it back"),
}
_OLLAMA_KEYS = {"llama": "llama3.2:3b", "embed": "nomic-embed-text", "qwen": "qwen3.5:4b"}


def offline_gb(gpu: bool = True) -> float:
    return round(sum(p[2] for k, p in PARTS.items() if p[1] == "offline" and (gpu or k not in ("cuda", "whisper_big"))), 1)


# ---------- where things are ----------
def _hf_hub() -> Path:
    if os.getenv("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    return Path(os.getenv("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub"


def whisper_folder(name: str) -> Path:
    return _hf_hub() / ("models--" + _REPOS.get(name, f"Systran/faster-whisper-{name}").replace("/", "--"))


def whisper_cached(name: str) -> bool:
    return any(whisper_folder(name).glob("snapshots/*/model.bin"))


def _site() -> Path:
    return Path(sysconfig.get_paths()["purelib"])


def cuda_installed() -> bool:
    return all((_site() / "nvidia" / name).is_dir() for name in ("cublas", "cudnn"))


def has_nvidia_gpu() -> bool:
    return os.getenv("JARVIS_ASSUME_GPU") == "1" or shutil.which("nvidia-smi") is not None  # the override is for measuring in CI


def _ollama_root() -> Path:
    return Path(os.getenv("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")


def _manifest(model: str) -> Path:
    name, _, tag = model.partition(":")
    return _ollama_root() / "manifests" / "registry.ollama.ai" / "library" / name / (tag or "latest")


def _ollama_bytes(model: str) -> int:
    try:
        found = json.loads(_manifest(model).read_text(encoding="utf-8"))
        return sum(layer.get("size", 0) for layer in [*found.get("layers", []), found.get("config", {})])
    except (OSError, ValueError):
        return 0


def ollama_exe():
    found = shutil.which("ollama")
    local = Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    return found or (str(local) if local.is_file() else None)


def _uv_cache() -> Path:
    if os.getenv("UV_CACHE_DIR"):
        return Path(os.environ["UV_CACHE_DIR"])
    return Path(os.environ["LOCALAPPDATA"]) / "uv" / "cache" if os.getenv("LOCALAPPDATA") else Path.home() / ".cache" / "uv"


def _wake_files() -> list:
    spec = importlib.util.find_spec("openwakeword")  # without importing it: that takes seconds
    if spec is None or not spec.origin:
        return []
    return [p for p in (Path(spec.origin).parent / "resources" / "models").glob("*") if p.suffix in (".onnx", ".tflite")]


def paths(key: str) -> list:
    """The files and folders that make up one part (only those that exist)."""
    from . import config
    found = {
        "packages": lambda: [Path(sys.prefix)] if sys.prefix != sys.base_prefix else [],
        "whisper_small": lambda: [whisper_folder(SMALL_WHISPER)],
        "whisper_big": lambda: [whisper_folder(BIG_WHISPER)],
        "captions": lambda: [whisper_folder(config.CAPTION_MODEL)],
        "voice": lambda: list(config.VOICES_DIR.glob("*.onnx*")),
        "wake": _wake_files,
        "speaker": lambda: [config.SPEAKER_MODEL],
        "pc_control": lambda: [_uv_cache()],
        "cuda": lambda: [_site() / "nvidia"],
        "encyclopedia": lambda: list((config.DATA_DIR / "encyclopedia").glob("*.zim*")),
        "kokoro": lambda: [_hf_hub() / "models--hexgrad--Kokoro-82M"],
        "chess": lambda: [config.ROOT / "engines"],
    }.get(key, lambda: [])()
    return [p for p in found if p.exists()]


def _files(path: Path, skip=()):
    if path.is_file():
        yield path
        return
    for folder, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if Path(folder, d) not in skip]
        yield from (Path(folder, name) for name in files if Path(folder, name) not in skip)


def _bytes(path: Path, skip=()) -> int:
    """Real disk use. The model cache links to its own files, some in a store beside the model's folder: each real file
    counts once, and links that lead anywhere else (a venv's Python) do not count."""
    total, seen = 0, set()
    inside = (os.path.realpath(path), os.path.realpath(_hf_hub()))
    for file in _files(path, skip):
        real = os.path.realpath(file)
        if real in seen or (file.is_symlink() and not real.startswith(inside)):
            continue
        seen.add(real)
        try:
            total += os.path.getsize(real)
        except OSError:
            pass
    return total


def _delete(path: Path) -> None:
    """Deletes one part's file or folder, and the model cache files it alone was linking to."""
    hub = os.path.realpath(_hf_hub()) + os.sep

    def targets(folder):
        return {real for f in _files(folder) if (real := os.path.realpath(f)).startswith(hub)}

    linked = targets(path)
    shutil.rmtree(path) if path.is_dir() else path.unlink()
    for other in _hf_hub().glob("models--*"):
        linked -= targets(other)
    for real in linked:
        if os.path.isfile(real):
            os.remove(real)


def size(key: str) -> int:
    """Bytes on disk now; 0 when it is not installed."""
    if key in _OLLAMA_KEYS:
        return _ollama_bytes(_OLLAMA_KEYS[key])
    skip = {_site() / "nvidia", *_wake_files()} if key == "packages" else ()  # listed as their own parts
    if key == "cuda" and not cuda_installed():
        return 0
    return sum(_bytes(p, skip) for p in paths(key))


def gb(n: int) -> str:
    return f"{n / 1e9:.2f} GB" if n >= 1e8 else f"{n / 1e6:.0f} MB"


# ---------- the choice ----------
def _choice_file() -> Path:
    config = sys.modules.get("jarvis.config")  # not imported here: setup asks before python-dotenv is installed
    return Path(config.DATA_DIR if config else os.getenv("JARVIS_DATA_DIR") or ROOT / "data") / "packs.json"


def choice():
    """True/False when setup or the app recorded whether you want the Offline pack; None when nobody has said."""
    try:
        return bool(json.loads(_choice_file().read_text(encoding="utf-8"))["offline"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def set_choice(offline: bool) -> None:
    _choice_file().parent.mkdir(parents=True, exist_ok=True)
    _choice_file().write_text(json.dumps({"offline": bool(offline)}), encoding="utf-8")


def wants_offline() -> bool:
    """You asked for it, or it is already here from before the pack existed."""
    said = choice()
    if said is not None:
        return said
    return any(_manifest(m).is_file() for m in _OLLAMA_KEYS.values()) or whisper_cached(BIG_WHISPER)


# ---------- the Storage page ----------
def storage() -> dict:
    rows = []
    for key, (name, pack, about, what, if_removed) in PARTS.items():
        used = size(key)
        if pack == "extra" and not used:
            continue
        rows.append({"key": key, "name": name, "pack": pack, "what": what, "installed": used > 0, "bytes": used,
                     "size": gb(used) if used else f"about {about} GB to download", "if_removed": if_removed,
                     "removable": used > 0 and key != "packages"})
    gpu = has_nvidia_gpu()
    missing = [r for r in rows if r["pack"] == "offline" and not r["installed"] and (gpu or r["key"] not in ("cuda", "whisper_big"))]
    return {"rows": rows, "total": gb(sum(r["bytes"] for r in rows)),
            "add": [[r["name"], f"about {PARTS[r['key']][2]} GB"] for r in missing],
            "add_gb": round(sum(PARTS[r["key"]][2] for r in missing), 1)}


def _python() -> str:
    exe = Path(sys.executable)
    plain = exe.with_name("python.exe")  # from the app we run under pythonw.exe, which has no output
    return str(plain) if exe.name.lower() == "pythonw.exe" and plain.is_file() else str(exe)


def _run(command) -> bool:
    def handle(stream):
        try:
            return stream.fileno()
        except (AttributeError, OSError, ValueError):
            return None
    # WHY the handles are passed: with no new window Windows gives the program no output, and you could not see the progress
    return subprocess.run(command, stdout=handle(sys.stdout), stderr=handle(sys.stderr), creationflags=NO_WINDOW).returncode == 0


def _pip(*args) -> bool:
    return _run([_python(), "-m", "pip", *args])


def _nvidia_packages() -> list:
    """Every installed nvidia-* package: the two asked for and whatever they pulled in."""
    found = {d.metadata["Name"] for d in metadata.distributions() if str(d.metadata["Name"]).lower().startswith("nvidia-")}
    return sorted(found) or list(CUDA_PACKAGES)


def _delete_model(model: str) -> str:
    from . import config
    request = urllib.request.Request(config.OLLAMA_URL.rstrip("/") + "/api/delete", json.dumps({"model": model, "name": model}).encode(),
                                     {"Content-Type": "application/json"}, method="DELETE")
    try:
        urllib.request.urlopen(request, timeout=60).close()
    except OSError:
        return "Ollama did not remove it: open the Ollama app from the Start menu and press Remove again."
    return ""


def remove(key: str) -> str:
    """Removes one part. "" when it is gone, else what to do."""
    if key not in PARTS or key == "packages":
        return "That part cannot be removed from here (delete the Jarvis folder to remove everything)."
    if key in _OLLAMA_KEYS:
        return _delete_model(_OLLAMA_KEYS[key])
    if key == "cuda":
        _pip("uninstall", "-y", *_nvidia_packages())
        try:
            if (_site() / "nvidia").is_dir():
                shutil.rmtree(_site() / "nvidia")  # pip leaves behind files it did not install itself
        except OSError:
            return "Windows is still using these files: quit Jarvis from the tray and press Remove again."
        return ""
    try:
        for path in paths(key):
            _delete(path)
    except OSError:
        return "Windows is still using these files: quit Jarvis from the tray and press Remove again."
    return ""


# ---------- adding the Offline pack ----------
def _download_whisper() -> bool:
    from faster_whisper.utils import download_model
    download_model(BIG_WHISPER)
    return True


def _download_encyclopedia() -> bool:
    from . import encyclopedia
    return encyclopedia.download(ask=lambda _q: "y") == 0


def install(say=print) -> int:
    """Downloads every missing Offline pack part, saying each size first. 0 = all there."""
    set_choice(True)
    gpu = has_nvidia_gpu()
    steps = []
    if gpu:
        steps += [("cuda", lambda: _pip("install", "-r", str(ROOT / "requirements-offline.txt"))), ("whisper_big", _download_whisper)]
    else:
        say("No NVIDIA graphics card found, so the graphics card files and the big Whisper model are left out.")
    exe = ollama_exe()
    from . import config
    brain = "llama" if config.OLLAMA_MODEL == _OLLAMA_KEYS["llama"] else "qwen"  # the one you picked (OLLAMA_MODEL in .env)
    for key in (brain, "embed"):
        steps.append((key, lambda model=_OLLAMA_KEYS[key]: bool(exe) and _run([exe, "pull", model])))
    steps.append(("encyclopedia", _download_encyclopedia))
    needed = sum(PARTS[k][2] for k, _ in steps if not size(k))
    free = shutil.disk_usage(ROOT).free / 1e9
    if needed and free - needed < 8:
        say(f"Not downloading: it needs about {needed:.1f} GB, only {free:.1f} GB is free and I keep 8 GB free.")
        return 1
    failed = []
    for key, step in steps:
        name, about = PARTS[key][0], PARTS[key][2]
        if size(key):
            say(f"{name}: already here ({gb(size(key))})")
            continue
        say(f"Downloading {name}, about {about} GB ...")
        try:
            ok = step()
        except Exception as err:  # one failed part must not stop the others
            say(f"  {err}")
            ok = False
        if not ok:
            failed.append(name + (" (install Ollama first, free:  winget install Ollama.Ollama )" if key in ("llama", "embed") and not exe else ""))
    if failed:
        say("Not installed: " + "; ".join(failed) + ". Run this again to retry; finished parts are skipped.")
        return 1
    say("Offline pack ready. Restart Jarvis (tray menu) to use it.")
    return 0


def plan() -> str:
    lines = ["Default install (online):"]
    lines += [f"  {p[0]:<28} about {p[2]} GB" for k, p in PARTS.items() if p[1] == "default"]
    lines += [f"Offline pack, only if you say yes (about {offline_gb(has_nvidia_gpu())} GB more, plus the free Ollama app, about 4 GB):"]
    lines += [f"  {p[0]:<28} about {p[2]} GB" for k, p in PARTS.items() if p[1] == "offline" and (has_nvidia_gpu() or k not in ("cuda", "whisper_big"))]
    return "\n".join(lines)


def main(argv=None) -> int:
    command = (argv if argv is not None else sys.argv[1:]) or ["list"]
    if command[0] == "plan":
        print(plan())
    elif command[0] == "wants-offline":
        return 0 if wants_offline() else 3
    elif command[0] == "online":
        set_choice(wants_offline())  # record it: a PC that already has the files keeps them
    elif command[0] == "install":
        return install(say=lambda text: print(text, flush=True))
    else:
        found = storage()
        for row in found["rows"]:
            print(f"{row['name']:<28} {row['pack']:<8} {row['size'] if row['installed'] else 'not installed'}")
        print(f"Total on disk: {found['total']}")
        if "--json" in command:
            print("JSON " + json.dumps({r["key"]: r["bytes"] for r in found["rows"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
