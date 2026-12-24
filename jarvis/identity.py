"""The assistant's name and voice, chosen by the user (kept in data/identity.json, never in .env).

With no file, or after a reset, the name is Jarvis and the voices are the ones from .env: nothing changes.
With another name, the rest of the code still works in "Jarvis": heard() turns your words into that before anything reads
them, and show() turns it back into the chosen name before anything is displayed or spoken. So there is one place to get right."""
import difflib
import json
import os
import re
import sys
import time

DEFAULT = "Jarvis"
# one offline (Piper, free, British) voice per gender of the online voice: matched by gender and accent only, not by sound
OFFLINE_VOICES = {"male": "en_GB-alan-medium", "female": "en_GB-alba-medium"}
SUGGESTIONS = ("Athena", "Orion", "Juniper", "Calypso", "Atlas", "Aurora")
ALIAS_ALIKE = 0.75  # how close Whisper's spelling must be to the name to be accepted as the name
NEVER_NAMES = frozenset("stop cancel abort halt yes no okay ok thanks thank bye goodbye hey hi hello please wait quit exit".split())
# everyday words: as a name they would wake him in ordinary talk
COMMON = frozenset("""about after again alright also always and another answer any are around back because been before being best better big
book both boy bring but buddy call came can car case chat check child come computer cool could day did do does done door down each
early eat end even ever every eye face fact family far fast father feel few find fine first food for found four friend from
full game gave get girl give go gone good got great had hand hard has have head hear help her here high him his home hope
hot hour house how idea just keep kind king knew know land large last late later learn leave left less let life light like line
little live long look lord lot love made make man many may maybe mean men might mind minute miss money month more most mother
move movie much music must my name near need never new news next nice night none not nothing now number off often old on once
one only open or other our out over own page part pass past people phone place plan play point put question quick quite read
ready real really right road room run said same saw say school see seem seen send set she should show side since sir small so
some song soon sorry sound speak start state still stop story study such sun sure take talk tell ten than that the their them
then there these they thing think this those though thought three through time today together told tomorrow tonight too took
top town tree true try turn two under until up upon us use very video voice wait walk want was watch water way we week well
went were what when where which while white who why will wind with woman word work world would write wrong year yes yet you
young your boss mate dude man mom dad bro sis baby honey google chrome youtube windows alexa siri cortana gemini claude
music video search volume pause next timer alarm note""".split())

_current = None  # the loaded file, read once per process: a change restarts the assistant
_testing = None  # a name being tried out in this process only (the 5-times test)


def _file():
    from . import config
    return config.DATA_DIR / "identity.json"


def data() -> dict:
    global _current
    if _current is None:
        try:
            _current = json.loads(_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _current = {}
        if not isinstance(_current, dict):
            _current = {}
    return _current


def reload() -> dict:
    global _current
    _current = None
    return data()


def signature():
    """Changes when the file does: the running assistant and the tray watch it."""
    try:
        return _file().stat().st_mtime_ns
    except OSError:
        return 0


def _write(value: dict):
    global _current
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value), encoding="utf-8")
    os.replace(temp, path)  # never a half-written file
    _current = value


def name() -> str:
    return _testing or str(data().get("name") or DEFAULT)


def is_custom() -> bool:
    return name().lower() != DEFAULT.lower()


def voice() -> str:
    """The chosen Gemini Live voice, or "" (then .env decides)."""
    return str(data().get("voice") or "")


def offline_voice() -> str:
    return str(data().get("offline_voice") or "")


def aliases() -> list:
    return [] if _testing else [str(a) for a in data().get("aliases", [])]


def clean(text: str) -> str:
    """"  nova " -> "Nova". "" when it cannot be a name (letters only, at most two words)."""
    words = str(text or "").split()
    if not 1 <= len(words) <= 2 or not all(re.fullmatch(r"[^\W\d_]{1,20}(?:['-][^\W\d_]{1,20})?", w) for w in words):
        return ""
    return " ".join(w[0].upper() + w[1:] for w in words)


def check(text: str):
    """(name or "", [warnings]). An empty name means it cannot be used; a warning still lets you use it."""
    wanted = clean(text)
    if not wanted:
        return "", ["Use one or two words with letters only."]
    words = wanted.lower().split()
    if any(w in NEVER_NAMES for w in words):
        return "", [f"“{wanted}” is a word you use to stop or answer. Pick another."]
    warnings = []
    letters = sum(len(w) for w in words)
    sounds = sum(len(re.findall(r"[aeiouy]+", w)) for w in words)
    longer = next(s for s in SUGGESTIONS if s.lower() != wanted.lower())
    if letters < 4 or sounds < 2:
        warnings.append(f"“{wanted}” is very short, so it will be missed or set off by accident. Try a longer one, such as {longer}.")
    if len(words) == 1 and words[0] in COMMON:
        warnings.append(f"“{wanted}” is a common word, so ordinary talk will wake it. Try a longer, unusual one, such as {longer}.")
    return wanted, warnings


def _names() -> str:
    return "|".join(re.escape(n) for n in sorted({name(), *aliases()}, key=len, reverse=True) if n)


def heard(text: str) -> str:
    """Words from your mouth or keyboard, made into what the rest of the code knows: your name for it becomes "Jarvis",
    and a "hey jarvis" meant for the old name no longer wakes it."""
    if not text or not is_custom():
        return text
    text = re.sub(r"\b(hey|hi|ok|okay|hello)([\s,.!]+)jarvis\b", r"\1\2someone", text, flags=re.I)
    text = re.sub(r"^(\W*)jarvis\b", r"\1someone", text, flags=re.I)
    return re.sub(rf"\b(?:{_names()})\b", DEFAULT, text, flags=re.I)


def show(text: str) -> str:
    """Text that is about to be seen or heard. Module paths (jarvis.log) and settings (JARVIS_DB) are left alone."""
    if not text or not is_custom():
        return text
    new = name()
    text = re.sub(r"\bjarvis dot log\b", "the log file", text, flags=re.I)
    text = re.sub(r"\b(hey[\s,]+)jarvis\b", lambda m: m.group(1) + new, text, flags=re.I)
    return re.sub(r"(?<![\w\\/.-])(?:Jarvis|JARVIS)(?![\w\\/]|[.-]\w)", new, text)


class _Shown:
    def __init__(self, stream):
        self._stream = stream

    def write(self, data):
        return self._stream.write(show(data))

    def __getattr__(self, attr):
        return getattr(self._stream, attr)


def filter_console():
    """For the tools you run by hand (doctor, enrol...): what they print uses the chosen name too."""
    if is_custom() and sys.stdout is not None and not isinstance(sys.stdout, _Shown):
        sys.stdout = _Shown(sys.stdout)


def own_window(title: str) -> bool:
    """Is this the title of one of the assistant's own windows?"""
    low = (title or "").strip().lower()
    mine = name().lower()
    return low.startswith("jarvis") or low == mine or low.startswith(mine + " ")


def alias_from(heard_text: str):
    """How Whisper spelt the name in one test try ("Nover" for Nova), when it is close enough to accept, else None."""
    mine = name().lower()
    found = re.findall(r"[^\W\d_]+", heard_text or "")
    n = len(mine.split())
    for i in range(len(found) - n + 1):
        word = " ".join(found[i:i + n]).lower()
        if word != mine and word not in COMMON and word not in NEVER_NAMES and difflib.SequenceMatcher(None, word, mine).ratio() >= ALIAS_ALIKE:
            return word.title()
    return None


class preview:
    """Try a name in this process without saving it."""

    def __init__(self, wanted):
        self.wanted = wanted

    def __enter__(self):
        global _testing
        _testing = self.wanted
        return self

    def __exit__(self, *exc):
        global _testing
        _testing = None


def save(new_name=None, new_voice=None, offline=None, new_aliases=None):
    value = dict(reload())
    if new_name is not None:
        if new_name.lower() != str(value.get("name") or DEFAULT).lower():
            value.pop("aliases", None)  # spellings of the old name
        value["name"] = new_name
    if new_voice is not None:
        value["voice"] = new_voice
    if offline is not None:
        value["offline_voice"] = offline
    if new_aliases is not None:
        value["aliases"] = list(new_aliases)
    value["asked"] = True
    _write(value)


def reset():
    """Back to Jarvis and the voices in .env."""
    _write({"asked": True})


# ---------- first start ----------
def first_start() -> bool:
    """True only on a PC where the assistant has never been used and nobody was asked yet."""
    from . import config
    if data().get("asked") or data().get("name"):
        return False
    used = ("traces.jsonl", "jarvis.db", "voiceprint.npz", "wake-triggers.csv", "app.json", "mic.json")
    return not any((config.DATA_DIR / f).exists() for f in used)


def asked():
    _write({**reload(), "asked": True})


# ---------- the 5-times test must not also wake the running assistant ----------
def _flag():
    from . import config
    return config.DATA_DIR / "name-test.flag"


def testing_started():
    path = _flag()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("1", encoding="utf-8")


def testing_finished():
    try:
        _flag().unlink()
    except OSError:
        pass


def test_running_elsewhere() -> bool:
    if _testing:
        return False  # this is the process doing the test
    try:
        return time.time() - _flag().stat().st_mtime < 90
    except OSError:
        return False
