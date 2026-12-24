""""Watch me" ... "done": your own clicks and typing in Jarvis's browser window become a saved script.

Nothing is recorded outside those two words or outside that window. Password and card boxes are never read, and a bank or payment
page throws the whole recording away. Replaying it asks yes or no before anything is sent, bought or deleted, like any script."""
import time

from .. import myrules, routines
from . import engine, guard, js, scripts

LIMIT_STEPS, LIMIT_SECONDS = 40, 600
_state = None


class Recording:
    def __init__(self, name: str):
        self.name, self.steps, self.why, self.secret = name, [], "", False
        self.started, self.last_act = time.monotonic(), float("-inf")
        self.entered = float("-inf")

    def abort(self, why: str):
        self.steps, self.why = [], why

    def page_opened(self, url: str):
        """You typed an address yourself (a navigation that no click or Enter of yours explains)."""
        if self.why or not url.startswith(("http://", "https://")):
            return
        if not self.steps or time.monotonic() - self.last_act > 3.0:
            if not (self.steps and self.steps[-1] == {"tool": "web_open", "args": {"address": url}}):
                self.steps.append({"tool": "web_open", "args": {"address": url}})

    def event(self, step: dict, title: str = "", url: str = ""):
        if self.why:
            return
        if time.monotonic() - self.started > LIMIT_SECONDS:
            return self.abort("I watched for ten minutes and you did not say done")
        if myrules.never_input(title) or myrules.bank_page(title) or myrules.bank_page(guard.site(url)):
            return self.abort("that page is private")
        kind, name = step.get("kind"), step.get("name", "")
        if kind == "secret" or step.get("secret") or routines.SECRET.search(name) or guard._SECRET_NAME.search(name):
            self.secret = True
            return
        now = time.monotonic()
        self.last_act = now
        if kind == "click":
            if now - self.entered < 0.5:
                return  # the browser "clicks" the submit button by itself when you press Enter
            if myrules.payment(name, title):
                return self.abort(f"{name} makes a payment")
            self.steps.append({"tool": "web_click", "args": {"target": name}})
        elif kind == "type":
            enter = bool(step.get("enter"))
            if enter:
                self.entered = now
            args = {"field": name, "text": step.get("value", ""), "press_enter": enter}
            last = self.steps[-1] if self.steps else None
            if last and last["tool"] == "web_type" and last["args"]["field"] == name:  # the same box, reported again
                args["press_enter"] = enter or last["args"]["press_enter"]
                self.steps.pop()
            if args["text"]:
                self.steps.append({"tool": "web_type", "args": args})
        if len(self.steps) > LIMIT_STEPS:
            self.abort("that was more than forty steps")


def watching() -> bool:
    return _state is not None


def _attach() -> None:
    """Browser thread: put the listeners into Jarvis's window (once per window)."""
    context = engine.context_of("visible")
    if not getattr(context, "_jarvis_watch", False):
        def record(source, step):
            if _state is not None:
                try:
                    _state.event(step, source["page"].title(), source["page"].url)
                except Exception:
                    _state.event(step)

        def navigated(frame):
            if _state is not None and frame.parent_frame is None:
                _state.page_opened(frame.url)

        context.expose_binding("jarvisRecord", record)
        context.add_init_script(js.RECORDER)
        for page in context.pages:
            page.on("framenavigated", navigated)
        context.on("page", lambda page: page.on("framenavigated", navigated))
        context._jarvis_watch = True
    for page in context.pages:
        for frame in page.frames:
            try:
                frame.evaluate(js.RECORDER)
            except Exception:
                pass


def start(name: str = "") -> str:
    """"" when watching, else why not."""
    global _state
    if _state is not None:
        return "I am already watching"
    if rules_game := _game():
        return rules_game
    taken = scripts.load()
    name = " ".join((name or "").split()) or next(f"watched task {n}" for n in range(1, len(taken) + 2) if f"watched task {n}" not in taken)
    recording = Recording(name)

    def begin():
        _attach()
        page = engine._session("visible").page
        page.bring_to_front()
        recording.page_opened(page.url)
    engine.run(begin)
    _state = recording
    return ""


def _game():
    from .. import gamemode
    return "game mode is on" if gamemode.why() else ""


def stop():
    """(saved name, note) or (None, why)."""
    global _state
    if _state is None:
        return None, "I was not watching"
    engine.on_page(lambda page: page.wait_for_timeout(300))  # the last events are still on their way
    recording, _state = _state, None
    if recording.why:
        return None, recording.why
    if len(recording.steps) < 2:
        return None, "I saw no steps in my browser window"
    saved = scripts.save(recording.name, recording.steps, watched=True)
    if not saved:
        return None, "I could not turn that into a script (it must start by opening a page, with no secrets in it)"
    return saved, "Password boxes were left out." if recording.secret else ""


def abandon() -> None:
    global _state
    _state = None

