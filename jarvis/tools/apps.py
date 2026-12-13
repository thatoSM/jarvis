import subprocess

from ..confirm import destructive

# Whitelist: the model can only pick a KEY from this dict. It never supplies a
# command, so it can't run anything else on your PC.
ALLOWED_APPS = {
    "notepad": "notepad",
    "calculator": "calc",
    "chrome": "chrome",
}


def _check_app(app_name: str):
    if app_name.strip().lower() not in ALLOWED_APPS:
        return f"I'm not allowed to open '{app_name}'. Allowed: {', '.join(ALLOWED_APPS)}."


# precheck: refuse non-whitelisted apps without bothering the user with a question
@destructive("Open {app_name}?", precheck=_check_app)
def open_app(app_name: str) -> str:
    """Open an application on the user's PC.

    Args:
        app_name: One of 'notepad', 'calculator' or 'chrome'.
    """
    key = app_name.strip().lower()
    try:
        # 'start' (via cmd) finds apps on the Windows PATH/App Paths; no shell=True,
        # and the only variable part comes from the whitelist above.
        subprocess.Popen(["cmd", "/c", "start", "", ALLOWED_APPS[key]])
    except OSError as err:
        return f"Couldn't open {key}: {err}"
    return f"Opened {key}."
