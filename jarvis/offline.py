"""What still works with no internet, and what does not. The lists are checked against the real code by
tests/test_offline_notice.py (it blocks the network and runs each "works" item), so they cannot quietly become untrue."""

WORKS = ["chat with the local model", "notes search", "PC actions like opening apps", "timers", "system status"]
DOES_NOT = ["web search", "Wikipedia (you only get an unverified answer from the local model)", "StudyStash search (your local notes are searched instead)"]

CAPABILITIES = "Still working offline: " + ", ".join(WORKS) + ". Not working offline: " + ", ".join(DOES_NOT) + "."

SPOKEN_OFFLINE = ("I'm offline. Still working: chat, notes search, PC actions, timers and system status. "
                  "Not working: web search, Wikipedia and StudyStash search.")
SPOKEN_BACK = "Back online."

PROMPT_OFFLINE = ("\nYou are OFFLINE right now (no internet) and run on a small local model. " + CAPABILITIES +
                  " Do not call web_search, wikipedia_lookup or search_studystash; if the user asks for one of those, say it needs the internet.")

_state = {"offline": False}


def set_offline(value: bool) -> None:
    _state["offline"] = bool(value)


def is_offline() -> bool:
    return _state["offline"]


def prompt_extra() -> str:
    return PROMPT_OFFLINE if _state["offline"] else ""
