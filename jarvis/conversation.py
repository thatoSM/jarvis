"""The Live model runs the conversation by MEANING: it calls conversation_control to end it, hold it, keep it open or shorten
the answers. An end is only carried out when your own latest words mean goodbye (means_goodbye): the model once ended a
conversation by itself because its job was done. (The phrase lists in followup.py are only the offline fallback.)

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
    "30 in a real conversation). shorter_answers: they want you to say less. Never call end because a job or an answer is "
    "finished, and never for a request or a question, even one that has a goodbye word in it (how to say goodbye in another "
    "language is a question).")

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


# Ways of saying "I am finished". WHY whole sentences: every part of what you said must be one of these or a filler word, so
# "that's it, that's the one" or "can you say goodbye in Sesotho" (a request with a goodbye in it) never end anything.
_CLOSING = (
    r"(?:good ?)?bye(?: bye)?(?: for now)?", r"(?:good ?)?night(?: night)?", r"(?:see|catch) (?:you|ya)(?: (?:later|soon|tomorrow|around))?",
    r"(?:talk|chat|speak) (?:to you )?(?:later|soon|tomorrow)", r"later(?: on)?", r"i(?:'m| am) (?:out|off)",
    r"(?:i(?:'m| am) )?(?:going|off|heading) (?:to (?:bed|sleep)|out)",
    r"(?:that's|that is|that will be|that'll be|that was) (?:all|it|everything)(?: (?:i needed|i need|from me|for (?:now|today|tonight)))?",
    r"that(?:'ll| will) (?:do|be all)(?: (?:for (?:now|today)|from me))?", r"(?:that's|that is) enough for (?:now|today|tonight)",
    r"that will be it for (?:now|today|tonight)", r"nothing (?:else|more)(?: (?:from me|for now|today|thanks))?",
    r"no more(?: questions)?", r"(?:i|we)(?:'m| am|'re| are) (?:all )?(?:good|done|sorted|fine|finished|set)(?: (?:here|now|for (?:now|today)|with you(?: for now)?))?",
    r"all (?:good|done|sorted)", r"(?:we're|we are) finished", r"leave it there", r"(?:you can |you may )?go off",
    r"(?:you can |you may |can you )?(?:rest|sleep|relax|switch (?:yourself )?off|turn (?:yourself )?off|shut (?:yourself )?(?:off|down)|power down|stop listening(?: to me)?|go to sleep)",
    r"(?:i'll|i will) (?:call|shout|holler) (?:you )?if i need (?:you|anything)", r"(?:stop|end) (?:the )?(?:conversation|listening)",
    r"no thanks?(?: you)?", r"sharp(?: sharp)?", r"sala(?: ?(?:hantle|kahle))", r"(?:tsamaea|hamba|sepela)(?: ?(?:hantle|kahle))",
    r"totsiens",
)
_FILLER = (r"ok(?:ay)?|i?ight|aight|alright|right|cool|nice|great|lekker|yeah|yes|yho|yo|no|nah|so|well|then|now|jarvis|please|thanks?(?: you)?|cheers|"
           r"shot|bru|bro|man|boss|mate|sir|buddy|my friend|for now|for today|today|tonight|just|actually|i think|bye")
_GOODBYE = re.compile(r"\b(?:" + "|".join(_CLOSING) + r")\b")
_FILL = re.compile(r"\b(?:" + _FILLER + r"|and)\b")


def means_goodbye(words: str) -> bool:
    """True when the whole of `words` is you finishing the conversation."""
    text = re.sub(r"[^a-z' ]+", " ", (words or "").lower().replace("\u2019", "'"))
    text = " ".join(text.split())
    rest, found = _GOODBYE.subn(" ", text)
    return bool(found) and not _FILL.sub(" ", rest).strip()


def is_question(words: str) -> bool:
    return bool(_QUESTION.search((words or "").strip()))


def log(words: str, action: str, seconds: float = 0.0) -> None:
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(config.DATA_DIR / "conversation-decisions.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "heard": words[:200], "decision": action,
                                "listen_seconds": round(seconds, 1)}, ensure_ascii=False) + "\n")
    except OSError:
        pass  # a log that cannot be written must never stop a conversation
