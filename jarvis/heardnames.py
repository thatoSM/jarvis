"""Google and this PC heard the same sound. Where they disagree on a name, this PC's word wins ("open Java" / "open Jarvis").

Nothing here maps one word to another: a word is only replaced when local Whisper heard a known name in its place and did not
hear the word Google wrote. So "open Java", heard as Java by both, still opens Java."""
import difflib
import re

from . import config, identity, names

ALIKE = 0.6  # how close Google's word must be to the name, so that an unrelated word is never swapped
_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)?")
_OPENS = re.compile(r"\b(?:open|launch|start|close|switch to|show)\b", re.I)


def opens(text) -> bool:
    """Do these words ask for an app by name? Only then is it worth waiting for the second hearing."""
    return bool(_OPENS.search(text or ""))


def _own_names():
    """Names that may stand anywhere in a sentence."""
    return ["Jarvis", *(w.strip() for w in config.WHISPER_HOTWORDS.split(",") if w.strip())]


def _app_names():
    from .tools import apps
    return [*names.installed(), *apps.EASY_APPS, *apps.ALIASES]


def correct(google, whisper, app_name=False) -> str:
    """`google` with its names replaced by the ones this PC heard. `app_name`: the whole text is the name of an app (a tool's
    argument). Otherwise an app name is only replaced after "open", "close" and the like."""
    if not google or not whisper:
        return google
    heard = [w.lower() for w in _WORD.findall(identity.heard(whisper))]
    own = {n.lower() for n in _own_names()}
    for name in dict.fromkeys([*_own_names(), *_app_names()]):
        wanted = [w.lower() for w in _WORD.findall(name)]
        if not wanted:
            continue
        found = list(_WORD.finditer(google))
        said = [m.group().lower() for m in found]
        if _count(heard, wanted) <= _count(said, wanted):
            continue
        best = None
        for size in (len(wanted), len(wanted) - 1, len(wanted) + 1):
            for at in range(0, len(said) - size + 1 if size > 0 else 0):
                span = said[at:at + size]
                if any(w in heard or w in identity.COMMON for w in span):
                    continue  # this PC heard that word too, or it is an everyday word: not a misheard name
                if name.lower() not in own and not app_name and not opens(google[:found[at].start()]):
                    continue
                alike = difflib.SequenceMatcher(None, "".join(span), "".join(wanted)).ratio()
                if alike >= ALIKE and (best is None or alike > best[0]):
                    best = alike, found[at].start(), found[at + size - 1].end()
        if best:
            google = google[:best[1]] + name + google[best[2]:]
    return google


def misheard(lesson: str, before: str) -> str:
    """A word of a new lesson that is only a mishearing of a name already in the talk ("Jaws" for "Jarvis"), else "".
    `before`: what was asked and done. A word that is itself the name of an app or of yours is never one."""
    if not opens(lesson):
        return ""
    known = {w.lower() for name in [*_own_names(), *_app_names()] for w in _WORD.findall(name)}
    talked = [w.lower() for w in _WORD.findall(before)]
    for word in (w.lower() for w in _WORD.findall(lesson)):
        if word in known or word in talked or word in identity.COMMON or len(word) < 3 or word.rstrip("s") in known or _OPENS.fullmatch(word):
            continue
        if any(t in known and difflib.SequenceMatcher(None, word, t).ratio() >= ALIKE for t in talked):
            return word
    return ""


def _count(words, part):
    return sum(words[i:i + len(part)] == part for i in range(len(words) - len(part) + 1))
