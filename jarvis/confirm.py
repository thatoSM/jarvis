"""Confirm-before-destructive-actions. Tools that change or delete things are
wrapped with @destructive: Jarvis asks you yes/no and only runs the tool on yes.
The check lives in the tool itself, so Gemini can't skip it by wording things cleverly."""
import difflib
import functools
import inspect
import re
import time

from . import overlay, stopflag, verify, look

_confirmer = None  # set by main.py: a function(question) -> bool for text or voice
_asking = False  # True while a yes/no question is open (backchannels stay quiet then)
_turn_open = False  # True only while one user utterance is being answered
_turn_asked = False  # did this utterance trigger a yes/no question?
_heard = ""  # what the speech-to-text wrote for this utterance: read back before any action
_declined = set()  # questions already answered "no" in this utterance
_waited = 0.0  # seconds spent waiting for the human, so latency stats can exclude it

YES = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "confirmed", "affirmative", "proceed"}
NO = {"no", "nope", "nah", "cancel", "stop", "dont", "don't", "negative", "never"}


MAX_ANSWER_WORDS = 6  # "yes please do it" fits; a whole sentence does not


_second_opinion = None  # Live: a function returning what local Whisper heard of the same words
_correction = None  # "no, I said X" given as the answer to a yes/no question
NUMBER_WORDS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}


def set_second_opinion(fn) -> None:
    global _second_opinion
    _second_opinion = fn


def set_correction(text) -> None:
    global _correction
    _correction = text


def take_correction():
    global _correction
    text, _correction = _correction, None
    return text


def _plain(text):
    words = re.findall(r"[a-z0-9']+", (text or "").lower())
    return [NUMBER_WORDS.get(w, w) for w in words if w not in ("jarvis", "hey", "please")]


def disagree(one, two) -> bool:
    """True when two transcripts of the same words differ in a number, or differ a lot."""
    a, b = _plain(one), _plain(two)
    if not a or not b:
        return False
    if [w for w in a if w.isdigit()] != [w for w in b if w.isdigit()]:
        return True
    return difflib.SequenceMatcher(None, " ".join(a), " ".join(b)).ratio() < 0.6


def set_confirmer(fn) -> None:
    global _confirmer
    _confirmer = fn


def is_yes(text: str) -> bool:
    found = re.findall(r"[a-z']+", text.lower())
    if len(found) > MAX_ANSWER_WORDS:
        return False  # a long ramble (TV, other people) is not an answer to "yes or no?"
    words = set(found)
    # Any "no" word wins, so "yes... actually no" is a no. Anything unclear is a no too.
    return bool(words & YES) and not (words & NO)


def says_no(text: str) -> bool:
    return bool(set(re.findall(r"[a-z']+", (text or "").lower())) & NO)


def begin_turn(heard: str = "") -> None:
    """Called when a new user utterance starts. Nothing carries over from earlier ones.
    `heard` is the words as the computer understood them: it is read back with every action question."""
    global _turn_open, _turn_asked, _heard
    _turn_open, _turn_asked, _heard = True, False, heard.strip()
    _declined.clear()
    verify.reset()  # the "did that step really work?" evidence is per request
    overlay.new_task()  # step numbers on the screen overlay start at 1 again


def end_turn() -> bool:
    """Close the utterance; returns True if it asked a yes/no question."""
    global _turn_open
    _turn_open = False
    _declined.clear()
    return _turn_asked


def turn_asked() -> bool:
    return _turn_asked


def is_asking() -> bool:
    return _asking


def ask(question: str) -> bool:
    global _waited, _asking, _turn_asked
    if _confirmer is None or not _turn_open:
        return False  # no way to ask, or no current utterance behind this call: no permission
    if question in _declined:
        return False  # the user already said no to this in this utterance: don't nag
    _turn_asked = True
    start = time.perf_counter()
    _asking = True
    look.waiting(True)
    try:
        # Read back what was heard, then the action: a mishearing is caught here, before anything runs
        spoken = f'I heard: "{_heard}". {question}' if _heard else question
        other = None
        if _second_opinion is not None:
            try:
                other = _second_opinion()
            except Exception as err:
                print(f"(second hearing check failed: {err})")
        if other and disagree(_heard, other):
            spoken = f'I heard two different things: "{_heard}" and "{other.strip()}". Check carefully. {question}'
        ok = bool(_confirmer(spoken))
        if not ok:
            _declined.add(question)
        return ok
    except (EOFError, KeyboardInterrupt):
        return False
    finally:
        _asking = False
        look.waiting(False)
        _waited += time.perf_counter() - start


def take_wait_time() -> float:
    """Return and reset the seconds spent waiting for answers."""
    global _waited
    waited, _waited = _waited, 0.0
    return waited


def destructive(question, precheck=None, ask_if=None):
    """Mark a tool as destructive. `question` is a template like "Open {app_name}?"
    or a function taking the tool's arguments. `precheck` may return a refusal
    string so we never ask about something that would be refused anyway.
    `ask_if` (optional) is a function of the same arguments: when it returns False the tool runs
    without a question (a harmless call of a tool that is only sometimes risky, like clicking)."""

    def decorate(fn):
        sig = inspect.signature(fn)

        # functools.wraps keeps the name, type hints and docstring Gemini reads
        @functools.wraps(fn)
        def guarded(*args, **kwargs):
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            if (stopped := stopflag.refusal()) is not None:  # stopped by voice / Esc: do not even ask
                return stopped
            if precheck and (problem := precheck(**bound.arguments)):
                return problem
            if ask_if and not ask_if(**bound.arguments):
                return fn(*args, **kwargs)
            text = question(**bound.arguments) if callable(question) else question.format(**bound.arguments)
            if not ask(text):
                return "The user said no, so nothing was changed. Do not try again unless they ask."
            if (stopped := stopflag.refusal()) is not None:  # stopped while the yes/no question was open
                return stopped
            return fn(*args, **kwargs)

        guarded.destructive = True
        return guarded

    return decorate
