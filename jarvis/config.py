"""Settings in one place so later stages (voice, memory...) can reuse them."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # reads the local .env file into environment variables

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small.en")
PIPER_VOICE = os.getenv("PIPER_VOICE", "en_GB-alan-medium")
VOICES_DIR = Path(__file__).resolve().parent.parent / "voices"  # next to requirements.txt

SYSTEM_PROMPT = (
    "You are Jarvis, a concise, witty British voice assistant. "
    "Keep answers short (1-3 sentences) because they will be spoken aloud later. "
    "Use your tools when they help: the time, opening an app, or searching the web."
)
