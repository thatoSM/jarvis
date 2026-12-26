"""Checks that everything Jarvis needs is installed, and says exactly how to fix what is not.
Run it any time:  python -m jarvis.doctor   (setup.ps1 runs it at the end)
FAIL = Jarvis can't run that mode. WARN = it still runs, just worse (slower, or no mic)."""
import importlib
import importlib.util
import os
import shutil
import sys

from . import identity, packs
from pathlib import Path

try:
    from . import config, genai_client
except ImportError as err:  # python-dotenv missing: nothing else can be checked
    print(f"[FAIL] Jarvis can't even load its settings ({err})\n       Fix: Run:  .\\venv\\Scripts\\python.exe -m pip install -r requirements.txt")
    sys.exit(1)

# (import name, pip name): everything in requirements.txt that our code imports
PACKAGES = [
    ("google.genai", "google-genai"), ("ddgs", "ddgs"), ("dotenv", "python-dotenv"),
    ("faster_whisper", "faster-whisper"), ("sounddevice", "sounddevice"), ("numpy", "numpy"),
    ("pynput", "pynput"), ("piper_tts", "piper-tts"), ("openwakeword", "openwakeword"),
    ("onnxruntime", "onnxruntime"), ("silero_vad_lite", "silero-vad-lite"),
]
ESPEAK_FIX = ("Run in PowerShell:  winget install eSpeak-NG.eSpeak-NG   (if winget says it can't find it, download and run the "
              "espeak-ng .msi from https://github.com/espeak-ng/espeak-ng/releases ), then close and reopen PowerShell")
REINSTALL = r"Run:  .\venv\Scripts\python.exe -m pip install -r requirements.txt   (then .\setup.ps1 again)"


def _packages():
    for module, pip_name in PACKAGES:
        try:
            importlib.import_module(module)
        except Exception as err:  # not only ImportError: a missing DLL or PortAudio raises OSError
            if module == "piper_tts":  # older piper-tts releases import as "piper"
                try:
                    importlib.import_module("piper")
                    continue
                except Exception:
                    pass
            yield "FAIL", f"Python package {pip_name} is not installed or can't load ({type(err).__name__}: {err})", REINSTALL


def _espeak_installed():
    """espeak-ng on PATH, in its default install folder, or bundled by the espeakng-loader package that Kokoro's phonemizer installs."""
    if shutil.which("espeak-ng"):
        return True
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base and (Path(base) / "eSpeak NG" / "espeak-ng.exe").exists():
            return True
    return importlib.util.find_spec("espeakng_loader") is not None


def _kokoro_model_cached():
    from huggingface_hub import try_to_load_from_cache
    found = try_to_load_from_cache("hexgrad/Kokoro-82M", "kokoro-v1_0.pth")
    return isinstance(found, str)  # a path when cached; None or a marker object when not


def _kokoro():
    """Kokoro is opt-in (TTS_ENGINE=kokoro). Any problem here is only a WARN: Jarvis falls back to Piper and still talks."""
    if config.TTS_ENGINE != "kokoro":
        return
    fallback = " Jarvis will use the Piper voice instead."
    if importlib.util.find_spec("kokoro") is None:
        yield "WARN", "Kokoro voice package is not installed." + fallback, (
            r"Run:  .\venv\Scripts\python.exe -m pip install -r requirements-kokoro.txt")
        return
    if not _espeak_installed():
        yield "WARN", "espeak-ng is not installed (Kokoro uses it to say unusual words)." + fallback, ESPEAK_FIX
    try:
        cached = _kokoro_model_cached()
    except ImportError:
        yield "WARN", "huggingface_hub is missing (Kokoro needs it)." + fallback, REINSTALL
        return
    if not cached:
        yield "WARN", "The Kokoro model is not downloaded yet." + fallback, (
            "Connect to the internet and run:  .\\venv\\Scripts\\python.exe -m jarvis.voices   (about 330MB, once)")
        return
    try:
        from . import voices
        voices.KokoroVoice()  # really loads the model and the voice, like Jarvis does at startup
    except Exception as err:
        yield "WARN", f"Kokoro is installed but did not load ({type(err).__name__}: {str(err)[:200]})." + fallback, (
            f"Check KOKORO_VOICE={config.KOKORO_VOICE} is a real voice (e.g. bm_george), then run .\\setup.ps1 again")


def _voice():
    model = config.VOICES_DIR / f"{config.PIPER_VOICE}.onnx"
    if not (model.exists() and model.with_suffix(".onnx.json").exists()):
        yield "WARN" if config.TTS_ENGINE == "kokoro" else "FAIL", f"Piper voice {config.PIPER_VOICE} is missing in {config.VOICES_DIR}" + (" (it is the backup voice if Kokoro fails)" if config.TTS_ENGINE == "kokoro" else ""), (
            f"Run:  .\\venv\\Scripts\\python.exe -m piper_tts.download_voices {config.PIPER_VOICE} --download-dir voices")


def _whisper_model():
    try:
        from faster_whisper.utils import download_model
    except ImportError:
        return  # already reported as a missing package
    for i, name in enumerate(config.whisper_models()):
        try:
            download_model(name, local_files_only=True)  # raises if not cached
        except Exception:
            # the first model is the one you asked for (FAIL); a missing CPU safety net only matters when the GPU is hot or full
            yield ("FAIL" if i == 0 else "WARN"), f"Whisper model {name} is not downloaded", (
                f"Connect to the internet and run .\\setup.ps1 again (about {1.6 if name == packs.BIG_WHISPER else 0.5} GB, once only)")


def _whisper_loaded():
    """What Whisper actually loaded the last time Jarvis started (the downloaded files only say what COULD load)."""
    try:
        kind, text, when = config.WHISPER_STATUS_FILE.read_text(encoding="utf-8").strip().split("|")
    except (OSError, ValueError):
        print("[info] Whisper: no start recorded yet (start Jarvis once)")
        return
    print(f"[info] Whisper at last start ({when}): {text}")
    if kind == "CPU fallback" and config.WHISPER_DEVICE != "cpu" and packs.wants_offline():  # the online install always uses the small model
        yield "WARN", f"Whisper is on the weaker CPU model: {text}", (
            "Close other GPU programs / let the GPU cool, then Restart Jarvis from the tray. Or set WHISPER_DEVICE=cpu to make it deliberate")


GAIN_WARN = 12.0  # AutoGain tops out at 16x: sitting at 12x or more means the mic itself is far too quiet


def _mic_gain():
    """Median auto-gain over the last wakes in data/wake-triggers.csv."""
    import csv
    from . import wakelog
    try:
        with open(wakelog.PATH, newline="", encoding="utf-8") as f:
            gains = [float(r["gain"]) for r in csv.DictReader(f) if r.get("gain")][-30:]
    except (OSError, ValueError, KeyError):
        return  # no wakes recorded yet
    if len(gains) < 3:
        return
    typical = sorted(gains)[len(gains) // 2]
    print(f"[info] Mic auto-gain over the last {len(gains)} wakes: about {typical:.0f}x")
    if typical >= GAIN_WARN:
        yield "WARN", f"The microphone is too quiet: Jarvis boosts it {typical:.0f}x to hear you (limit {GAIN_WARN:.0f}x)", (
            "Windows Settings > System > Sound > Input > your microphone > Properties > raise Input volume (try 100) "
            "and turn on Microphone Boost in Additional device properties > Levels; sit closer. Then Restart Jarvis")


def _wake_models():
    try:
        import openwakeword
    except ImportError:
        return
    folder = Path(openwakeword.__file__).parent / "resources" / "models"
    needed = ["hey_jarvis_v0.1.onnx", "embedding_model.onnx", "melspectrogram.onnx"]
    missing = [n for n in needed if not (folder / n).exists()]
    if missing:
        yield "FAIL", f"Wake word model files missing: {', '.join(missing)}", (
            "Connect to the internet and run .\\setup.ps1 again (the download is ~5MB)")


def _env_key():
    key = config.GEMINI_API_KEY
    if not key and config.PREFER_BACKEND == "ollama":
        return  # fully offline setup: no key needed
    if not key:
        yield "FAIL", "GEMINI_API_KEY is empty in .env", (
            "Get a free key at https://aistudio.google.com/apikey, open .env in Notepad, "
            "paste it right after GEMINI_API_KEY= (no spaces, no quotes), save")
    elif key != key.strip(" \"'") or " " in key:
        yield "FAIL", "GEMINI_API_KEY has a space or quote in it", "Edit .env so the line is exactly GEMINI_API_KEY=yourkey"


def _model_call(client, types, model):
    client.models.generate_content(model=model, contents="hi", config=types.GenerateContentConfig(max_output_tokens=1))


def _gemini_model():
    """One tiny real call, so a retired model name fails here and not at the first chat.
    Gemini says 503 now and then, so the fallback model is tested too: FAIL only when BOTH fail."""
    key = config.GEMINI_API_KEY
    if not key:
        if config.PREFER_BACKEND != "ollama":  # _env_key already FAILs for this
            yield "WARN", "Skipped the Gemini model test (no API key)", "Set GEMINI_API_KEY in .env first"
        return
    if os.getenv("JARVIS_SKIP_MODEL_CHECK"):  # CI has only a fake key, so a real call can't pass
        yield "WARN", "Skipped the Gemini model test (JARVIS_SKIP_MODEL_CHECK is set)", "Remove that setting to test the model"
        return
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        return  # already reported as a missing package
    client = genai.Client(api_key=key)
    names = list(dict.fromkeys([config.GEMINI_MODEL, config.GEMINI_FALLBACK_MODEL]))
    errors = []
    for name in names:
        try:
            _model_call(client, types, name)
        except Exception as err:
            errors.append((name, str(err)[:200]))
            continue
        if not errors:
            return  # the main model works
        main, why = errors[0]
        yield "WARN", f"Main Gemini model '{main}' failed ({why}) but the fallback '{name}' works, so Jarvis still answers", (
            "A 503 or 429 is usually temporary: run the doctor again later. If it says 404 NOT_FOUND, set GEMINI_MODEL to a current name "
            "from https://ai.google.dev/gemini-api/docs/models")
        return
    detail = "; ".join(f"'{n}': {e}" for n, e in errors)
    yield "FAIL", f"No Gemini model worked: {detail}", (
        "If it says 404 NOT_FOUND or a quota/limit error, set GEMINI_MODEL to a current name from https://ai.google.dev/gemini-api/docs/models "
        "(GEMINI_MODEL is the main one, GEMINI_FALLBACK_MODEL the backup). Other errors: check your key and internet")


def _groq():
    if not config.GROQ_API_KEY:
        return  # optional
    from .firstrun import check_groq
    if check_groq(config.GROQ_API_KEY) == "refused":
        yield "WARN", "Groq refused GROQ_API_KEY, so there is no backup brain", "Make a new key at https://console.groq.com/keys and run .\\run.ps1 -Mode setup"


def _looks_not_found(text):
    low = text.lower()
    return "not found" in low or "not supported for" in low or "404" in low


def explain_live_failure(client, name, err):
    """Tell a wrong API version from a missing model. Both give 'not found'; the models list (v1beta) decides which."""
    text = str(err)
    if not _looks_not_found(text):
        return f"{name}: {text[:100]}"
    try:
        client.models.get(model=name if name.startswith("models/") else f"models/{name}")
    except Exception:
        return f"{name}: MISSING MODEL (this key cannot see it at all; pick another in GEMINI_LIVE_MODEL)"
    return (f"{name}: WRONG API VERSION or old google-genai (the model exists, but Live refused it on {genai_client.LIVE_API_VERSION}; "
            f"run .\\setup.ps1 to install the pinned google-genai)")


def _live():
    """Can Gemini Live connect with this key? Tries each model in GEMINI_LIVE_MODEL and says which one worked."""
    key = config.GEMINI_API_KEY
    if not config.LIVE_ENABLED or not key or os.getenv("JARVIS_SKIP_MODEL_CHECK"):
        return
    try:
        import asyncio
        from google import genai
        from google.genai import types
    except ImportError:
        return
    client = genai_client.live_client(genai, types)  # the same v1beta client Jarvis uses

    async def try_model(name):
        async with client.aio.live.connect(model=name, config=types.LiveConnectConfig(response_modalities=["AUDIO"])):
            return True

    errors = []
    for name in config.LIVE_MODELS:
        try:
            asyncio.run(asyncio.wait_for(try_model(name), 20))
            print(f"[info] Gemini Live connected with {name} ({genai_client.LIVE_API_VERSION})")
            return
        except Exception as err:
            errors.append(explain_live_failure(client, name, err))
    yield "WARN", "Gemini Live did not connect (" + "; ".join(errors) + "): Jarvis will use Whisper for every request", (
        "Check the key and internet. MISSING MODEL: pick a current Live model from https://ai.google.dev/gemini-api/docs/models "
        "and set GEMINI_LIVE_MODEL=... in .env. WRONG API VERSION: re-run setup.ps1. Or LIVE=0 to stop trying")


def _live_voice():
    """LIVE_VOICE must be a real Gemini Live voice name; an unknown one is ignored (default voice), so it is only a WARN."""
    from . import livevoices
    if config.LIVE_VOICE and livevoices.canonical(config.LIVE_VOICE) is None:
        yield "WARN", f"LIVE_VOICE={config.LIVE_VOICE} is not a Gemini Live voice, so the default voice is used", (
            r"Run .\run.ps1 -Mode voices to hear them, then .\run.ps1 -Mode setvoice -Voice Kore (or any name from the list)")


def _speaker():
    """The speaker lock is optional: every problem is a WARN, Jarvis then answers any voice."""
    if not config.SPEAKER_VERIFY:
        return
    if not config.SPEAKER_PRINT.exists():
        yield "WARN", "Nobody has enrolled (no voiceprint.npz): Jarvis answers any voice, including the TV", r"Run:  .\run.ps1 -Mode enrol   (8 sentences, about 2 minutes)"
    try:
        from . import speakerid
        speakerid.Embedder()  # imports sherpa-onnx and loads the 26 MB model, like Jarvis does
    except Exception as err:
        yield "WARN", f"Speaker lock cannot load ({type(err).__name__}: {str(err)[:150]}): Jarvis will answer any voice", (
            r"Run .\setup.ps1 again (installs sherpa-onnx and downloads the 26 MB speaker model)")
        return


def _pc_control():
    """PC control is optional: every problem is a WARN, Jarvis then simply has no pc_* tools that work."""
    if not config.PC_CONTROL:
        return
    try:
        import mcp  # noqa: F401
    except ImportError:
        yield "WARN", "The 'mcp' package is missing, so PC control cannot start", r"Run .\setup.ps1 again (it installs the packages in requirements.txt)"
        return
    if config.PC_MCP_COMMAND:
        return  # your own command: nothing we can check without starting it
    try:
        import uv  # noqa: F401
    except ImportError:
        yield "WARN", "The 'uv' package is missing, so PC control cannot start Windows-MCP", r"Run .\setup.ps1 again (it installs the packages in requirements.txt)"


def _ollama():
    from .ollama_brain import status
    if config.PREFER_BACKEND != "ollama" and not packs.wants_offline():
        print("[info] Offline pack not installed (answers need internet). To add it:  .\\setup.ps1 -Offline")
        return
    running, installed = status()
    if not running:
        yield "WARN", f"Ollama is not running at {config.OLLAMA_URL} (only needed for --offline and as a fallback)", (
            "Install from https://ollama.com/download and open the app, then run .\\setup.ps1 -Offline")
    elif not installed:
        yield "WARN", f"Ollama is running but the model {config.OLLAMA_MODEL} is not downloaded", f"Run:  ollama pull {config.OLLAMA_MODEL}"


def _gpu():
    """GPU info comes from nvidia-smi (ships with the driver). Whisper uses the GPU unless WHISPER_DEVICE=cpu, it is hot or VRAM is short."""
    from . import gpu
    info = gpu.read()
    if info is None:
        if config.WHISPER_DEVICE == "cuda" or (config.WHISPER_DEVICE == "auto" and packs.wants_offline()):
            yield "WARN", f"WHISPER_DEVICE={config.WHISPER_DEVICE} but nvidia-smi found no NVIDIA GPU: Whisper will use the CPU model ({config.WHISPER_CPU_MODEL}), which mishears more", (
                "Update your NVIDIA driver (https://www.nvidia.com/drivers)")
        else:
            print(f"[info] No NVIDIA GPU found by nvidia-smi (fine: he hears you with {config.WHISPER_CPU_MODEL} on the processor)")
        return
    free = info.total_mb - info.used_mb
    print(f"[info] GPU {info.name}: {info.temp_c} C, VRAM {info.used_mb}/{info.total_mb} MB used ({free} MB free). Whisper {config.WHISPER_MODEL} wants about {config.WHISPER_VRAM_MB} MB free, WHISPER_DEVICE={config.WHISPER_DEVICE}")
    if info.temp_c >= config.GPU_WARN_C:
        yield "WARN", f"GPU is at {info.temp_c} C (limit {config.GPU_WARN_C} C): Whisper will use the CPU model until it cools", (
            "Close games or other GPU programs and check case airflow")
    elif config.WHISPER_DEVICE != "cpu" and free < config.WHISPER_VRAM_MB:
        yield "WARN", f"Only {free} MB of VRAM free: Whisper {config.WHISPER_MODEL} will not fit and the CPU model is used", (
            "Close other GPU programs (a loaded Ollama model keeps 2-3 GB until OLLAMA_KEEP_ALIVE runs out)")


def _audio():
    try:
        import sounddevice as sd
        devices = sd.query_devices()
    except Exception as err:
        yield "WARN", f"Could not list audio devices ({err})", "Check Windows Settings > System > Sound"
        return
    if not any(d["max_input_channels"] > 0 for d in devices):
        yield "WARN", "No microphone found: --voice and --wake need one (text mode is fine)", (
            "Plug in a mic, then Windows Settings > System > Sound > Input")
    if not any(d["max_output_channels"] > 0 for d in devices):
        yield "WARN", "No speakers found: Jarvis can't talk (use --mute)", "Windows Settings > System > Sound > Output"


def _python():
    if sys.version_info[:2] != (3, 12):
        yield "WARN", f"Python {sys.version_info.major}.{sys.version_info.minor} is not 3.12 (the tested version)", (
            "Install Python 3.12 from https://www.python.org/downloads/ and delete the venv folder, then run .\\setup.ps1")


def run() -> int:
    identity.filter_console()
    problems = {"FAIL": 0, "WARN": 0}
    for check in (_python, _packages, _kokoro, _voice, _whisper_model, _whisper_loaded, _mic_gain, _wake_models, _env_key, _gemini_model, _groq, _live, _live_voice, _speaker, _pc_control, _ollama, _gpu, _audio):
        for level, what, fix in check():
            problems[level] += 1
            print(f"[{level}] {what}\n       Fix: {fix}")
    if problems["FAIL"]:
        print(f"\n{problems['FAIL']} problem(s) must be fixed before Jarvis can run fully.")
    else:
        print("All required checks passed." + (f" ({problems['WARN']} warning(s) above.)" if problems["WARN"] else ""))
    return 1 if problems["FAIL"] else 0


if __name__ == "__main__":
    os.chdir(config.VOICES_DIR.parent)  # so ".env" etc. are found no matter where it is run from
    sys.exit(run())
