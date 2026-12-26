"""The Live model runs the conversation by MEANING: it calls conversation_control to end it, hold it, keep it open or shorten
the answers. The typed brain has end_conversation for the same decision; the small offline model is asked (judge). No list of goodbye phrases exists.

Every decision is written to data\\conversation-decisions.jsonl, on this PC only, so a wrong one can be looked up."""
import json
import queue
import re
import threading
import time

from . import checkpoint, config, confirm, request, stopflag

NAME = "conversation_control"
ACTIONS = ("end", "hold", "stay", "shorter_answers")
AFTER_TALK = 30.0  # seconds the line stays open in silence
PROMPT = (
    " You also decide how the conversation goes, with conversation_control. Judge by what the user means, in any words, slang or "
    "language, never by fixed phrases. Before each reply ask yourself: do they still want or expect anything from you? Call end "
    "when they do not: they turn down more help, say they are satisfied or sorted, let you rest or stop, or sign off, even as a "
    "plain statement with no goodbye in it. A friendly reply alone leaves the microphone open, so call end as well as replying. "
    "Going off, resting or switching off said to you only ends the conversation: never shut down the PC or quit for it. NOT an "
    "end: they found the thing they wanted, they thank you and ask for something new, or they thank you in the middle of a task. "
    "hold: they ask you to wait. stay: only to change how long you keep listening (normally 30 seconds). "
    "shorter_answers: they want you to say less. Never call end because a job or an answer is "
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
    if len(text.split()) < 2 or stopflag.is_stop_phrase(text) or request.dismissal(text) or _STATUS.search(text):
        return False
    return bool(checkpoint.wants_action(text) or _QUESTION.search(text))


def may_end(words: str, job_words: str | None) -> bool:
    """The model decides whether `words` are a goodbye. The one thing checked here is that there ARE new words of yours: a job
    he has just done for them (`job_words`: what he called a tool for) is not a goodbye. WHY: he once hung up because the job was done."""
    words = (words or "").strip()
    return bool(words) and not (job_words and words.startswith(job_words))


_ended = False
_judging = None  # the offline brain making up its mind while the answer is being spoken


def begin_reply() -> None:
    """A new reply starts: what was decided about the one before does not count any more."""
    global _ended, _judging
    _ended, _judging = False, None


def end_conversation() -> str:
    """End the conversation. Call it when the user signs off or wants nothing more from you, in any words, slang or language
    ("nah I'm sorted", "I'm out, later", "let's leave it there"). Not for a request, a question or a plain thank you in the
    middle of something, and never because a job is finished."""
    global _ended
    if confirm.current().results:  # these words were a job: the same rule as in a Live conversation
        return "NOT ENDED: the user asked for something. Answer that."
    _ended = True
    return "Say ONE short goodbye and nothing else."


# WHY a question of its own, without the chat or the tools: asked inside the chat, the small offline model recognised 1 of 30
# goodbyes (0 of 30 with another wording). Asked like this: 28 of 30, with 3 of 30 lookalikes taken as goodbyes (26 December).
SIGNED_OFF = ("You label the last thing a person said to a voice assistant. done = they are leaving, saying goodbye, or need nothing "
              "more. more = they ask, tell or correct something, or keep talking. Reply with one word: done or more. Examples: "
              '"bye" = done. "thanks, I have what I came for" = done. "time for me to sleep" = done. "what is sleep" = more. '
              '"thanks, next question" = more. "stop the music" = more.')


def judge(ask) -> None:
    """Runs `ask` (True = the user signed off) beside the speech, so the decision costs no waiting."""
    global _judging
    verdict = queue.Queue(1)
    _judging = verdict

    def work():
        try:
            verdict.put(bool(ask()))
        except Exception:
            verdict.put(False)  # no verdict: the conversation simply stays open
    threading.Thread(target=work, daemon=True, name="signed-off").start()


def take_ended(wait: float = 3.0) -> bool:
    """Did the model decide that your last words ended the conversation? Asking clears it."""
    verdict, ended = _judging, _ended
    begin_reply()
    if ended or verdict is None:
        return ended
    try:
        return verdict.get(timeout=wait)
    except queue.Empty:
        return False


def log(words: str, action: str, seconds: float = 0.0) -> None:
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(config.DATA_DIR / "conversation-decisions.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "heard": words[:200], "decision": action,
                                "listen_seconds": round(seconds, 1)}, ensure_ascii=False) + "\n")
    except OSError:
        pass  # a log that cannot be written must never stop a conversation
