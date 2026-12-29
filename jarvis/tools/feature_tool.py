"""Lets the model switch Jarvis's own features (jarvis/features.py), so "open the camera" is something he can do."""
import re
import time

from .. import confirm, features, intent
from .. import result as res

# the camera asked for without its name (27 and 28 December: "See what I see" was refused, and then "Turn it on")
_ASKS_WITHOUT_ITS_NAME = {"camera": r"see what i see|look at me|what am i (?:holding|wearing)"}
_SWITCH_IT = re.compile(r"^\W*(?:(?:yes|okay|ok|please|jarvis|now)\W+)*(?:turn|switch) (?:it|that) (?:back )?on\b(?:\W+\w+){0,2}\W*$", re.I)
OFFER_SECONDS = 120.0
_told = {}  # feature -> when you were told to say it: "turn it on" right after means that one


def jarvis_feature(feature: str, on: bool) -> str:
    """Turn one of your own features on or off when the user asks, for example the camera.

    Args:
        feature: its short name from your list of features, such as "camera" or "news".
        on: true to turn it on, false to turn it off.
    """
    name = feature.strip().lower()
    if name not in features.FEATURES:
        return res.failed(f"There is no feature called {feature}. The features are: {', '.join(features.FEATURES)}.", "no_feature")
    label, spoken, _module = features.FEATURES[name]
    if on and name in features.OFF_BY_DEFAULT:
        # WHY: camera and phone are private. A web page the model reads must not be able to switch them on.
        words = f"{intent.heard() or ''} | {confirm.current().own_words()}"  # both are his voice: one ear may mishear "camera"
        asked = "|".join(x for x in (spoken, _ASKS_WITHOUT_ITS_NAME.get(name)) if x)
        said = confirm.current().words or intent.heard() or ""
        answering = (time.monotonic() - _told.get(name, float("-inf")) < OFFER_SECONDS
                     and bool(_SWITCH_IT.match(said)))
        if name == "phone" or not (answering or re.search(rf"\b(?:{asked})\b", words or "", re.I)):
            _told[name] = time.monotonic()
            line = f"Say \"turn on the {name}\" and I will."
            return res.refused(f"NOT DONE: only the user's own words turn on {label}. {line}", "person_only", say=line)
    _told.pop(name, None)
    return res.of(features._set(name, label, bool(on)))
