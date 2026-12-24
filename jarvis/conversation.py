"""The Live model runs the conversation by MEANING, not by a list of phrases: it calls conversation_control to end it, hold it,
keep it open or shorten the answers. (The phrase lists in followup.py are only the offline fallback.)

Every decision is written to data\\conversation-decisions.jsonl, on this PC only, so a wrong one can be looked up."""
import json
import re
import time

from . import checkpoint, config, followup, request, stopflag

NAME = "conversation_control"
ACTIONS = ("end", "hold", "stay", "shorter_answers")
AFTER_JOB, AFTER_TALK = 8.0, 30.0  # seconds the line stays open: a finished simple job, or a question / real conversation
PROMPT = (
    " You also decide how the conversation goes, with conversation_control. Judge by what the user means, in any words, slang or "
    "language, never by fixed phrases. Before each reply ask yourself: do they still want or expect anything from you? Call end "
    "when they do not: they turn down more help, say they are satisfied or sorted, let you rest or stop, or sign off, even as a "
    "plain statement with no goodbye in it. A friendly reply alone leaves the microphone open, so call end as well as replying. "
    "Going off, resting or switching off said to you only ends the conversation: never shut down the PC or quit for it. NOT an "
    "end: they found the thing they wanted, they thank you and ask for something new, or they thank you in the middle of a task. "
    "hold: they ask you to wait. stay: only to change how long you keep listening (about 8 seconds after a finished simple job, "
    "30 after a question or in a real conversation). shorter_answers: they want you to say less.")

def conversation_control(action: str, seconds: int = 0) -> str:
    """Steer this conversation. Call it when the user means to end it, asks you to wait, or wants shorter answers.

    Args:
        action: end, hold, stay or shorter_answers
        seconds: How long to keep listening (hold and stay only); 0 = the usual time
    """
    return action  # handled by the Live session itself (jarvis/live.py)


_STATUS = re.compile(r"\b(how long|how far|are you (?:done|still|there)|you there|still (?:busy|working|looking)|what are you doing|"
                     r"any luck|hurry up|take your time|status)\b", re.I)
_QUESTION = re.compile(r"\?\s*$|^\W*(?:jarvis\W+)?(?:what|when|who|where|why|which|how|is|are|can|could|do|does|did|will)\b|\bsummari[sz]e\b|\btell me\b", re.I)


def new_request(words: str) -> bool:
    """True when `words` ask for something else, so the job in hand is dropped. A side remark ("how long?", "thanks") is not."""
    text = (words or "").strip()
    if len(text.split()) < 2 or stopflag.is_stop_phrase(text) or followup.is_end_phrase(text) or request.dismissal(text) or _STATUS.search(text):
        return False
    return bool(checkpoint.wants_action(text) or _QUESTION.search(text))


def log(words: str, action: str, seconds: float = 0.0) -> None:
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(config.DATA_DIR / "conversation-decisions.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "heard": words[:200], "decision": action,
                                "listen_seconds": round(seconds, 1)}, ensure_ascii=False) + "\n")
    except OSError:
        pass  # a log that cannot be written must never stop a conversation
