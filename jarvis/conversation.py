"""Ending a conversation is decided by MEANING: after each of your sentences the active brain is asked one yes/no question,
"is the user ending the conversation?" (judge / ENDING_QUESTION). WHY not only a tool the model may call: the small offline
model never called it (0 of 30 goodbyes). The Live model's conversation_control still holds, keeps open and shortens.
No list of goodbye phrases exists.

Every decision is written to data\\conversation-decisions.jsonl, on this PC only, so a wrong one can be looked up."""
import json
import queue
import re
import threading
import time

from . import checkpoint, config, confirm, request, stopflag

NAME = "conversation_control"
ACTIONS = ("end", "hold", "stay", "shorter_answers", "not_for_me")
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
    "language is a question). A complaint about you, or about how things keep going wrong, is not an end either. "
    "not_for_me: what you hear is clearly not said to you, such as a video, a programme, or people talking to each other, also right "
    "after you were woken. Call it and say nothing at all. If it could be meant for you, answer it.")

def conversation_control(action: str, seconds: int = 0) -> str:
    """Steer this conversation. Call it when the user means to end it, asks you to wait, or wants shorter answers.

    Args:
        action: end, hold, stay, shorter_answers or not_for_me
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


# WHY a question of its own, without the chat prompt or the tools: asked inside the chat, the small offline model recognised
# 1 of 30 goodbyes. WHY examples: with them it recognised 28 of 30 (26 December).
ENDING_QUESTION = (
    "You are shown the last turns of a talk between a person and a voice assistant. Answer one question about the person's LAST "
    "sentence: is the user ending the conversation? Reply with one word, yes or no. yes = they say goodbye, are leaving, let the "
    "assistant go or rest, or need nothing more. no = they ask for, tell or correct something, explain what they will do with a "
    'thing, or keep talking. A complaint about the assistant is not an end. Examples: "bye" = yes. "thanks, I have what I came for" = yes. "time for me to sleep" = yes. '
    '"what is sleep" = no. "thanks, next question" = no. "stop the music" = no. '
    '"I\'ll keep the volume like that, it resets tonight anyway" = no.')


SURE_QUESTION = (
    "A voice assistant is about to hang up on a person. Look at the person's LAST sentence. Are those words themselves about "
    "ending this talk: saying goodbye, leaving, sending the assistant away, or needing nothing more? A complaint, a worry, a "
    "remark about how well the assistant works, or anything you are unsure of is no. Reply with one word, yes or no.")


def ending_input(words: str, history=()) -> str:
    """The turns the question is asked about. `history`: (role, text) pairs, oldest first."""
    lines = [f"{'Person' if role == 'user' else 'Assistant'}: {text.strip()[:200]}" for role, text in list(history)[-4:] if text.strip()]
    return "\n".join([*lines, f'Person\'s LAST sentence: "{words.strip()[:300]}"', "Is the user ending the conversation?"])


def yes_or_no(reply: str):
    """True, False, or None when the reply is neither."""
    found = re.search(r"\b(yes|no)\b", (reply or "").lower())
    return None if found is None else found[1] == "yes"


_ended = False
_judging = None  # the answer to the question, on its way


def begin_reply() -> None:
    """A new reply starts: what was decided about the one before does not count any more."""
    global _ended, _judging
    _ended, _judging = False, None


def judge(ask, after=None) -> None:
    """Runs `ask` (True, False or None) beside the speech, so the decision costs no waiting. `after` runs once it is known."""
    global _judging
    verdict = queue.Queue(1)
    _judging = verdict

    def work():
        try:
            verdict.put(ask())
        except Exception as err:
            print(f"(could not ask whether you are done: {type(err).__name__}: {str(err)[:100]})")
            verdict.put(None)
        if after:
            try:
                after()
            except Exception:
                pass
    threading.Thread(target=work, daemon=True, name="ending-question").start()


def end_conversation() -> str:
    """End the conversation. Call it when the user signs off or wants nothing more from you, in any words, slang or language
    ("nah I'm sorted", "I'm out, later", "let's leave it there"). Not for a request, a question or a plain thank you in the
    middle of something, and never because a job is finished."""
    global _ended
    if confirm.current().results:  # these words were a job: the same rule as in a Live conversation
        return "NOT ENDED: the user asked for something. Answer that."
    _ended = True
    return "Say ONE short goodbye and nothing else."


def take_ended(wait: float = 10.0) -> bool:
    """Were your last words the end of the conversation? Asking clears it. The answer to the question wins; with none, what the
    model said by calling end_conversation."""
    verdict, called = _judging, _ended
    begin_reply()
    if verdict is None:
        return called
    try:
        answer = verdict.get(timeout=wait)
    except queue.Empty:
        return called
    return called if answer is None else answer


def log(words: str, action: str, seconds: float = 0.0) -> None:
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(config.DATA_DIR / "conversation-decisions.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "heard": words[:200], "decision": action,
                                "listen_seconds": round(seconds, 1)}, ensure_ascii=False) + "\n")
    except OSError:
        pass  # a log that cannot be written must never stop a conversation
