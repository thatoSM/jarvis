"""Lets the model switch Jarvis's own features (jarvis/features.py), so "open the camera" is something he can do."""
import re

from .. import confirm, features, intent
from .. import result as res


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
        words = f"{intent.heard() or ''} | {confirm.current().words or ''}"  # both are his voice: one ear may mishear "camera"
        if name == "phone" or not re.search(rf"\b(?:{spoken})\b", words or "", re.I):
            line = f"Say \"turn on the {name}\" and I will."
            return res.refused(f"NOT DONE: only the user's own words turn on {label}. {line}", "person_only", say=line)
    return res.of(features._set(name, label, bool(on)))
