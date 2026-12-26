"""The model's one way to your plugins (jarvis/plugins.py). One tool for all of them, so a new file costs no model memory."""
from .. import plugins
from .. import result as res
from ..confirm import destructive


def _question(action, name, text):
    p = plugins.find(name)
    more = " PC control means it can do anything on this PC." if plugins.PC in p.permissions else ""
    return f"Turn on the plugin {p.name}? It says: {p.what.rstrip('.')}. It asks for {p.asks}.{more}"


def _precheck(action, name, text):
    """Only for "on": never ask about a plugin that could not be turned on."""
    if action.strip().lower() != "on":
        return None
    p = plugins.find(name)
    if p is None:
        return res.failed(f"There is no plugin called {name!r} in the plugins folder.", "not_found")
    if p.problem:
        return res.refused(f"I will not run the plugin {p.name}: {p.problem}.", "not_allowed", say=f"I will not run {p.name}: {p.problem}.")
    if plugins.enabled(p):
        return res.ok(f"The plugin {p.name} is already on.", "the approval list")
    return None


@destructive(_question, precheck=_precheck, ask_if=lambda action, name, text: action.strip().lower() == "on")
def use_plugin(action: str, name: str = "", text: str = "") -> str:
    """The user's own plugins (extra tools). Use it for "plugins", or a job no other tool does: list them first.

    Args:
        action: list, on, off or run.
        name: The plugin's name, for on, off and run.
        text: For run: what the user asked the plugin to do.
    """
    action = action.strip().lower()
    if action == "list":
        lines = [f"{p.name}: {p.what} Asks for {p.asks}. " + (f"REFUSED: {p.problem}." if p.problem else "On." if plugins.enabled(p) else "Off.")
                 for p in plugins.found()]
        return res.ok("\n".join(lines) or "The plugins folder is empty.", "the plugins folder")
    p = plugins.find(name)
    if p is None:
        return res.failed(f"There is no plugin called {name!r}. Call use_plugin with action list.", "not_found")
    if action == "on":  # you said yes
        plugins.enable(p)
        return res.ok(f"The plugin {p.name} is on.", "the approval list")
    if action == "off":
        plugins.disable(p.name)
        return res.ok(f"The plugin {p.name} is off.", "the approval list")
    if action != "run":
        return res.failed("action must be list, on, off or run.", "bad_arguments")
    if p.problem:
        return res.refused(f"I will not run the plugin {p.name}: {p.problem}.", "not_allowed")
    if not plugins.enabled(p):
        return res.refused(f"The plugin {p.name} is off (new or changed). Call use_plugin with action on, so that the user is asked.", "not_enabled",
                           say=f"The plugin {p.name} is off. Say: turn on the {p.name} plugin.")
    try:
        answer, broke = plugins.run(p, text)
    except RuntimeError as err:
        return res.failed(f"The plugin {p.name} failed: {err}", "error", say=f"The plugin {p.name} failed.")
    if broke:
        plugins.disable(p.name)
        return res.refused(f"I stopped the plugin {p.name} and turned it off: it tried to use {broke}, which you did not allow.", "not_allowed",
                           say=f"I stopped {p.name} and turned it off. It tried to use {broke}.")
    return res.ok(answer, "the plugin ran; what it says is not checked")
