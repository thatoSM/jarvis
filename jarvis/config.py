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
    "Use your tools when they help: the time, opening an app, searching the web, "
    "saving or recalling facts about the user, study notes, and searching the user's StudyStash library. "
    "When the user tells you something personal worth keeping, save it with remember_fact. "
    "To delete a note, find its number with list_notes or search_notes first. "
    "Tools that open apps or delete things ask the user for a yes/no themselves, "
    "so never ask for confirmation yourself: just call the tool."
)
HISTORY_LIMIT = 20  # how many past messages to reload at startup


def system_prompt() -> str:
    """Base prompt plus saved facts, so Jarvis knows the user from the first message."""
    from . import memory  # imported here to avoid loading sqlite until needed
    facts = memory.all_facts()
    if not facts:
        return SYSTEM_PROMPT
    return SYSTEM_PROMPT + "\nKnown facts about the user:\n" + "\n".join(f"- {k}: {v}" for k, v in facts)
