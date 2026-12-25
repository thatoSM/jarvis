"""What was heard: your "no, I said X" corrections, used the next time, and a warning when the microphone is far too quiet."""
import csv
import re

from . import config, confirm, correction, health, myrules, names, wakelog

_FILLER = {"the", "a", "an", "please", "my", "up", "can", "you", "could", "now", "for", "me"}
MIC_GAIN_WARN = 8.0


def _words(text):
    return re.findall(r"[^\W_]+", (text or "").lower())


def same(one, two) -> bool:
    """The same request, give or take "the", "please", spacing and number words."""
    def key(text):
        return "".join(w for w in confirm._plain(text) if w not in _FILLER)
    return key(one) == key(two)


# --- your corrections ---
_previous = ""


def note(text) -> None:
    """Call with each thing you said. "no, I said X" teaches that the sentence before it meant X."""
    global _previous
    meant = correction.parse(text)
    if meant and _previous and not same(_previous, meant):
        # WHY never a risky one: a learned line must not turn harmless words into a delete or a send
        if not myrules.asks_for(meant):
            data = names.corrections()
            data.setdefault("phrases", {})["".join(_words(_previous))] = meant
            health.write_json(names._corrections_file(), data)
    _previous = meant or (text or "").strip()


def fix(text) -> str:
    """What you meant by `text`, when you have corrected exactly these words before."""
    learned = names.corrections().get("phrases", {}).get("".join(_words(text)))
    return learned or text


# --- the microphone ---
def mic_warning(path=None, device="") -> str:
    """"" when fine, else what to change in Windows: the last wakes needed far too much boost. Nothing is changed for you."""
    try:
        with open(path or wakelog.PATH, newline="", encoding="utf-8") as f:
            gains = sorted(float(r["gain"]) for r in list(csv.DictReader(f))[-30:] if r.get("gain"))
    except (OSError, ValueError, KeyError):
        return ""
    if len(gains) < 3 or gains[len(gains) // 2] <= MIC_GAIN_WARN:
        return ""
    mic = device or "your microphone"
    return (f"Your microphone is very quiet: I have to boost it {gains[len(gains) // 2]:.0f} times. In Windows open Settings, System, "
            f"Sound, Input, {mic}, and set Input volume to 100. If it is already 100: press Windows and R, type mmsys.cpl, open Recording, "
            f"{mic}, Properties, Levels, and set Microphone Boost to +20 dB.")


def mic_advice_once(path=None, device="", marker=None) -> str:
    """The warning the first time only. It may be said again after the microphone has been fine in between."""
    marker = marker or config.DATA_DIR / "mic-advice-given.txt"
    warning = mic_warning(path, device)
    try:
        if not warning:
            marker.unlink(missing_ok=True)
        elif marker.exists():
            return ""
        else:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(warning, encoding="utf-8")
    except OSError:
        pass  # a note that cannot be kept must not stop the warning
    return warning
