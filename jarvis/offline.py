"""What still works with no internet, and what does not. The lists are checked against the real code by
tests/test_offline_notice.py (it blocks the network and runs each "works" item), so they cannot quietly become untrue."""
from . import packs


WORKS = ["chat with the local model", "notes search", "screen reading", "PC actions like opening apps", "timers", "system status"]
DOES_NOT = ["web search", "StudyStash search (your local notes are searched instead)"]

CAPABILITIES = "Still working offline: " + ", ".join(WORKS) + ". Not working offline: " + ", ".join(DOES_NOT) + "."

SPOKEN_OFFLINE = ("I'm offline. Still working: chat, notes search, screen reading, PC actions, timers and system status. "
                  "Not working: web search and StudyStash search.")
SPOKEN_BACK = "Back online."
NO_PACK = "I'm offline. Simple PC commands and timers still work. To chat without internet, add the Offline pack."


def spoken_offline() -> str:
    """Never promise local chat on an install that chose not to download a local model."""
    return NO_PACK if packs.choice() is False else SPOKEN_OFFLINE

PROMPT_OFFLINE = ("\nYou are OFFLINE right now (no internet) and run on a small local model. " + CAPABILITIES +
                  " Do not call web_search or search_studystash; if the user asks for one of those, say it needs the internet."
                  " Never invent a fact. If a question assumes something that is not true, say it is not true. If you are not sure,"
                  " say you do not know. You cannot know news, weather, scores or prices: say so.")

_state = {"offline": False}


def set_offline(value: bool) -> None:
    _state["offline"] = bool(value)


def is_offline() -> bool:
    return _state["offline"]


def prompt_extra() -> str:
    return PROMPT_OFFLINE if _state["offline"] else ""


# ---- the offline model can never see the screen ----
import re  # noqa: E402

from . import config as _config  # noqa: E402

SCREEN_REFUSAL = _config.PC_NEEDS_INTERNET  # one sentence for every "the offline model cannot see or touch the PC" case
_SCREEN_ASK = re.compile(
    r"\b(my|the|this|your|that)\s+(screen|monitor|display|window|tab|browser|desktop)\b"
    r"|\b(solve|read|translate|explain|summari[sz]e)\s+(this|that|it)\b|\bwhat(?:'s| is| does)\s+(this|that)\s+(say|mean|show)\b"
    r"|\b(click|double[- ]click|scroll|type\s+(?:this|that|into|in)|press\s+(?:the\s+)?(?:enter|button)|take a screenshot)\b",
    re.I)
_SIGHT_CLAIM = re.compile(
    r"\bi\s+(?:can\s+)?see\b|\b(?:on|in) your (?:screen|browser|window|monitor)\b|\bthe screen (?:shows|says|displays)\b"
    r"|\bi(?:'ve| have)?\s+(?:clicked|scrolled|typed|taken a screenshot)\b|\blooking at your screen\b", re.I)


_DONE_CLAIM = re.compile(
    r"^\W*(?:done\b|note saved|timer set|(?:(?:sure|okay|ok|got it|alright)\W+)?i(?:'ve| have|'ll| will) "
    r"(?:set|saved|added|noted|sent|deleted|opened|started|cancelled|wake|remind)\b)"
    r"|\blet me (?:check|search|look)\b|\bi (?:have )?(?:found|searched) (?:a|an|the|your|some|\d)", re.I)
NOT_DONE = "I did not actually do that. Try a short command, like: search my notes for plants."
DONT_KNOW = "I don't know that one."


def claims_done(answer: str) -> bool:
    """"Done." with no tool run is a made-up action."""
    return bool(_DONE_CLAIM.search(answer or ""))


def is_screen_request(text: str) -> bool:
    """A request about the screen or a click/type on the PC: only Gemini (online) can do those."""
    return bool(_SCREEN_ASK.search(text or ""))


def claims_sight(answer: str) -> bool:
    """The local model wrote as if it had looked at the screen or clicked something. It has no way to, so it is made up."""
    return bool(_SIGHT_CLAIM.search(answer or ""))
