"""Settings in one place so later stages (voice, memory...) can reuse them."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # reads the local .env file into environment variables

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
# Offline mode (Ollama). The default model is chosen for a 6GB GPU: see "Offline mode" in README.md
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")  # not named OLLAMA_HOST: Ollama itself reads that one, in a different format
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:3b")  # 3B = small enough to share the 6GB GPU safely; bigger models are opt-in via .env
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "60s")  # Ollama frees the VRAM this long after the last question
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")  # small (about 270 MB), runs on Ollama for local notes search
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "4096"))  # bigger = more VRAM; 4096 fits the tools + chat
OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "120"))  # first request also loads the model into VRAM
PREFER_BACKEND = os.getenv("JARVIS_BACKEND", "gemini").lower()  # "ollama" = always offline first
# Barge-in (--barge-in with --wake): talking over Jarvis stops him. Tune these if he stops himself or ignores you.
BARGE_VAD = float(os.getenv("BARGE_VAD", "0.6"))  # how sure the voice detector must be (0-1)
BARGE_MIN_MS = int(os.getenv("BARGE_MIN_MS", "100"))  # about 4 voiced frames: a short word like "stop" is only 130-160 ms; his echo alone never reached 3 in the real log
BARGE_MIN_LEVEL = float(os.getenv("BARGE_MIN_LEVEL", "0.003"))  # mic quieter than this is never you (lower it for a very quiet mic)
BARGE_ECHO_MARGIN = float(os.getenv("BARGE_ECHO_MARGIN", "1.5"))  # your voice must be this many times louder than his echo
# Backchannels (--backchannel with --wake): a quiet "mm-hm" while you talk for a long time
BACKCHANNEL_MIN_SECONDS = float(os.getenv("BACKCHANNEL_MIN_SECONDS", "6"))  # you must have spoken this long
BACKCHANNEL_COOLDOWN = float(os.getenv("BACKCHANNEL_COOLDOWN", "12"))  # minimum seconds between two of them
BACKCHANNEL_PHRASES = [p.strip() for p in os.getenv("BACKCHANNEL_PHRASES", "mm-hm,uh-huh").split(",") if p.strip()]
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small.en")
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "cpu").strip().lower()  # "cpu" (default, int8, no heat) or "cuda" (opt-in, faster but warms the GPU)
GPU_WARN_C = int(os.getenv("GPU_WARN_C", "80"))  # doctor warns at this GPU temperature (degrees C)
PIPER_VOICE = os.getenv("PIPER_VOICE", "en_GB-alan-medium")


def _flag(name, default):
    """True/False setting from .env: 1/true/yes/on mean on, 0/false/no/off mean off."""
    value = os.getenv(name)
    return default if value is None else value.strip().lower() in {"1", "true", "yes", "on"}


# Voice: Piper is the default (it sounded better and faster on the PC). Kokoro is opt-in: TTS_ENGINE=kokoro in .env
TTS_ENGINE = os.getenv("TTS_ENGINE", "piper").strip().lower()  # "piper" or "kokoro"
KOKORO_VOICE = os.getenv("KOKORO_VOICE", "bm_george")  # British male: bm_george, bm_lewis, bm_daniel, bm_fable
KOKORO_SPEED = float(os.getenv("KOKORO_SPEED", "1.0"))
KOKORO_DEVICE = os.getenv("KOKORO_DEVICE", "cpu")  # "cpu" keeps the 6GB GPU free for Whisper/Ollama; "cuda" needs a CUDA build of torch
# Little sounds (made in code, nothing to download)
WAKE_CHIME = _flag("WAKE_CHIME", True)  # a short "ding" when "hey jarvis" is heard
THINKING_SOUND = _flag("THINKING_SOUND", True)  # a soft hum from the end of your sentence until he starts talking
# Barge-in is on by default now (it worked on the PC's speakers). BARGE_IN_DEFAULT=0 in .env or --no-barge-in (run.ps1 -NoBargeIn) turns it off.
BARGE_IN_DEFAULT = _flag("BARGE_IN_DEFAULT", True)
# Wake word: "auto" lifts a quiet mic before the model hears it (a number like 3 = fixed gain, 1 = off).
_wake_gain = os.getenv("WAKE_GAIN", "auto").strip().lower()
WAKE_GAIN = None if _wake_gain in ("", "auto") else float(_wake_gain)
WAKE_THRESHOLD = float(os.getenv("WAKE_THRESHOLD", "0.30"))  # real "hey jarvis" scores on the PC (10 tries): 0.33 0.37 0.38 0.39 0.45 0.50 0.55 0.58 0.83 0.94
WAKE_WORDS = _flag("WAKE_WORDS", True)  # also wake when Whisper hears "jarvis" in a short phrase (backup for the wake model)
WAKE_DEBUG = _flag("WAKE_DEBUG", False)  # 1 = print near-miss wake scores, to paste when "hey jarvis" is ignored
BARGE_DEBUG = _flag("BARGE_DEBUG", False)  # 1 = print one line per audio frame while he talks, to paste when barge-in misbehaves
# After he finishes talking, keep listening this many seconds without "hey jarvis". 0 = old behaviour (wake word every time).
FOLLOWUP_SECONDS = float(os.getenv("FOLLOWUP_SECONDS", "8"))
FOLLOWUP_MIN_LEVEL = float(os.getenv("FOLLOWUP_MIN_LEVEL", "0.003"))  # a follow-up recording whose loudest moment is quieter than this is room noise or his echo, not you
FOLLOWUP_BEEP = _flag("FOLLOWUP_BEEP", True)  # a short beep when the follow-up window opens = "talk now"
FOLLOWUP_SETTLE = float(os.getenv("FOLLOWUP_SETTLE", "0.4"))  # quiet gap before the follow-up mic opens, so his room echo has died away
# Live subtitles (a click-through bar at the bottom of the screen; CPU only). The tray menu "Show captions" overrides CAPTIONS.
CAPTIONS = _flag("CAPTIONS", True)
CAPTION_PARTIALS = _flag("CAPTION_PARTIALS", True)  # show your words while you are still talking (tiny Whisper on the CPU); 0 = only when you finish
CAPTION_MODEL = os.getenv("CAPTION_MODEL", "tiny.en")  # about 75 MB, downloaded the first time
CAPTION_EVERY = float(os.getenv("CAPTION_EVERY", "1.2"))  # seconds between live updates
CAPTION_FADE = float(os.getenv("CAPTION_FADE", "4"))  # seconds after the last words before the bar fades out
CAPTION_LINES = int(os.getenv("CAPTION_LINES", "2"))
CAPTION_LINE_CHARS = int(os.getenv("CAPTION_LINE_CHARS", "60"))  # characters per line before wrapping
CAPTION_LOW_CONF = float(os.getenv("CAPTION_LOW_CONF", "0.5"))  # words Whisper is less sure of than this are greyed
CAPTION_FONT_SIZE = int(os.getenv("CAPTION_FONT_SIZE", "22"))
CAPTION_BOTTOM_PX = int(os.getenv("CAPTION_BOTTOM_PX", "90"))  # gap above the screen bottom (clears the taskbar)
DASHBOARD_WAIT = float(os.getenv("DASHBOARD_WAIT", "20"))  # seconds to wait for the startup system scan before skipping the summary
ROOT = Path(__file__).resolve().parent.parent  # the folder with requirements.txt
VOICES_DIR = ROOT / "voices"

SYSTEM_PROMPT = (
    "You are Jarvis, a concise, witty British voice assistant. "
    "Keep answers short (1-3 sentences) because they will be spoken aloud later. "
    "Use your tools when they help: the time, opening an app, searching the web, looking things up on Wikipedia, "
    "saving or recalling facts about the user, study notes, and searching the user's StudyStash library. "
    "For questions about the computer itself (health, disks, memory, startup programs, projects) use system_check and "
    "system_details, and system_action to change something. "
    "When the user tells you something personal worth keeping, save it with remember_fact. "
    "If a Wikipedia answer says it is unverified or offline, tell the user that. "
    "To delete a note, find its number with list_notes or search_notes first. "
    "Tools that open apps or delete things ask the user for a yes/no themselves, "
    "so never ask for confirmation yourself: just call the tool. "
    "If your previous reply was cut off by the user, never offer to continue or ask whether to continue: just answer their new message. "
    "Earlier messages are only background: never repeat an earlier request, act only on the user's latest message."
)
HISTORY_LIMIT = 20  # how many past messages to reload at startup


def system_prompt() -> str:
    """Base prompt plus saved facts, so Jarvis knows the user from the first message."""
    from . import memory  # imported here to avoid loading sqlite until needed
    facts = memory.all_facts()
    if not facts:
        return SYSTEM_PROMPT
    return SYSTEM_PROMPT + "\nKnown facts about the user:\n" + "\n".join(f"- {k}: {v}" for k, v in facts)
