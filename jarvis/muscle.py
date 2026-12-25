"""Muscle memory: a job that needed several steps and worked is remembered, and next time runs on this PC with no Google call.

Ideas from PreAct (arXiv 2606.17929: compile a run, check before every step, keep it only if a re-run works) and speculative
execution for voice agents (arXiv 2610.07641: act on partial words, validate before using it). No code of theirs is used.

A step is a tool, an app window and a control's NAME, never a screen position. Words that change are a blank ({text}).
Nothing is learned from a request that asked you yes or no, touched your ASK FIRST list, or typed words you did not say.
  new      learned once; the first replay is its check (every step must succeed)
  trusted  a replay worked
  broken   a step differed: forgotten until it succeeds the slow way again
Starting before you finish talking needs a trusted job whose undo has worked at least once; one failed undo switches it off."""
import json
import re

from . import config, health, myrules, request, routines
from . import result as res

# tools a job may be made of; looking around is left out, it does nothing
STEPS = ("open_app", "open_website", "pc_use", "pc_press", "pc_type_window", "pc_wait_for")
_SKIP = request.LOOKS - {"pc_wait_for"}
EARLY_WORDS = 3


def path():
    return config.DATA_DIR / "muscle.json"


def load() -> dict:
    try:
        return json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(jobs) -> None:
    health.write_json(path(), jobs)


def words_of(text) -> str:
    text = re.sub(r"^\W*(?:(?:ok|okay|hey jarvis|jarvis|please|can you|could you)\W+)*", "", (text or "").strip(), flags=re.I)
    return " ".join(text.lower().split()).strip(" .!?")


def _private(text) -> bool:
    return bool(routines.SECRET.search(text or ""))


def _safe_step(name, args) -> bool:
    if name not in STEPS or any(_private(str(v)) for v in args.values()):
        return False
    if name == "pc_use":
        return not myrules.asks_for(str(args.get("control", "")))
    if name == "pc_press":
        return not re.search(r"enter|return|delete|del\b|alt\+f4|ctrl\+w", str(args.get("keys", "")), re.I)
    return True


def compile_job(words, raw):
    """(template, steps) from the tools one request ran, or None when it must not be learned.
    `raw` is [(tool, arguments, worked)] with a click already turned into pc_use with the control's name."""
    said = words_of(words)
    if not said or _private(said) or myrules.asks_for(said):
        return None
    steps, blank = [], None
    for name, args, worked in raw:
        if name in _SKIP:
            continue
        args = {k: v for k, v in (args or {}).items() if v not in ("", None, False)}
        if not worked or not _safe_step(name, args):
            return None
        if name in ("pc_type_window", "pc_use") and args.get("text"):
            typed = words_of(str(args["text"]))
            if not typed or typed not in said or (blank and blank != typed):
                return None  # words you did not say may be private: never saved
            blank, args = typed, {**args, "text": "{text}"}
        steps.append({"tool": name, "args": args})
    if len(steps) < 2:
        return None
    return (said.replace(blank, "{text}") if blank else said), steps


def learn(req):
    """Call when a request is over. Never raises."""
    try:
        if req is None or req.asked or req.stopped or not req.results:
            return None
        job = compile_job(req.words, req.raw)
        if job is None:
            return None
        template, steps = job
        jobs = load()
        known = jobs.get(template)
        if known and known["steps"] == steps and known["state"] != "broken":
            return template
        jobs[template] = {"steps": steps, "state": "new", "undo_tested": False, "early_off": bool(known and known.get("early_off"))}
        save(jobs)
        print(f"(muscle memory: learned {len(steps)} steps for {template!r}; the next time is its check)")
        return template
    except Exception as err:
        print(f"(muscle memory: could not learn: {type(err).__name__}: {err})")
        return None


def match(words, jobs=None):
    """(template, job, blank) for the job these words name exactly, else None."""
    said = words_of(words)
    for template, job in (load() if jobs is None else jobs).items():
        if job["state"] == "broken":
            continue
        pattern = re.escape(template).replace(re.escape("{text}"), "(.+)")
        if found := re.fullmatch(pattern, said):
            return template, job, found[1] if found.groups() else ""
    return None


def _tools():
    from .tools import ALL_TOOLS
    return {f.__name__: f for f in ALL_TOOLS}


def _do(steps, blank, tools):
    """Run the steps through the real tools, so every safety check applies. (steps done, what went wrong or None)."""
    for i, step in enumerate(steps):
        args = {k: (blank if v == "{text}" else v) for k, v in step["args"].items()}
        try:
            result = res.of(tools[step["tool"]](**args))
        except Exception as err:
            return i, f"{type(err).__name__}"
        if result.status not in (res.OK, res.UNCONFIRMED) or (result.status == res.UNCONFIRMED and step["tool"] == "pc_use"):
            return i, result.say
    return len(steps), None


def undo_steps(steps):
    """The steps that reverse a job, newest first. None when one of them has no way back."""
    back = []
    for step in reversed(steps):
        name, args = step["tool"], step["args"]
        if name == "pc_wait_for":
            continue
        if name == "pc_type_window":
            back.append({"tool": "pc_press", "args": {"keys": "ctrl+z", "target": args["window"]}})
        elif name == "pc_press" and args.get("keys", "").lower().replace(" ", "") in ("ctrl+t", "ctrl+n"):
            back.append({"tool": "pc_press", "args": {"keys": "ctrl+w", "target": args.get("target", "")}})
        elif name == "open_website":
            back.append({"tool": "pc_press", "args": {"keys": "ctrl+w", "target": "browser"}})
        elif name == "open_app":
            back.append({"tool": "pc_press", "args": {"keys": "alt+f4", "target": args.get("app_name", "")}})  # asks you first if it holds unsaved work
        else:
            return None
    return back or None


_before = {}  # job -> the windows that were open before its last replay


def open_windows():
    from . import winfocus
    return sorted(title.lstrip("*") for _handle, title in winfocus.windows())


def undo(template, tools=None) -> bool:
    jobs = load()
    job = jobs.get(template)
    back = job and undo_steps(job["steps"])
    if not back:
        return False
    done, problem = _do(back, "", tools or _tools())
    if problem is None and template in _before and open_windows() != _before[template]:
        problem = "not the same windows as before"  # e.g. ctrl+w closed the whole app: that undo is not clean
    job["undo_tested"] = problem is None
    job["early_off"] = job.get("early_off") or problem is not None  # one failed undo: never early again
    save(jobs)
    return problem is None


def replay(template, blank="", tools=None):
    """Run a learned job. A Result, or None when nothing was done (then it is done the slow way)."""
    from . import correction
    jobs = load()
    job = jobs.get(template)
    if not job:
        return None
    tools = tools or _tools()
    _before[template] = open_windows()
    done, problem = _do(job["steps"], blank, tools)
    job["state"] = "trusted" if problem is None else "broken"
    save(jobs)
    if problem is None:
        if undo_steps(job["steps"]):
            correction.did(template.replace("{text}", blank), lambda: undo(template, tools))
        return res.ok("Done.", "every step succeeded", say="Done.")
    print(f"(muscle memory: step {done + 1} of {template!r} differed: {problem})")
    if done == 0:
        return None
    return res.partial(f"I did {done} of {len(job['steps'])} steps and then it differed. {problem}", "differs",
                       say=f"I got {done} steps in and then something was different, so I stopped.")


def early(partial, jobs=None):
    """The one job your words so far can only mean, when it may start before you finish. Else None."""
    said = words_of(partial)
    if len(said.split()) < EARLY_WORDS:
        return None
    jobs = load() if jobs is None else jobs
    fits = [t for t in jobs if t.startswith(said) or (t.split("{text}")[0] and said.startswith(t.split("{text}")[0]) and "{text}" in t)]
    if len(fits) != 1 or "{text}" in fits[0]:
        return None
    job = jobs[fits[0]]
    if job["state"] != "trusted" or not job.get("undo_tested") or job.get("early_off") or myrules.asks_for(fits[0]):
        return None
    return fits[0]


def settle(template, running, words, otherwise):
    """You finished talking and `template` was started early (`running` is its future). Same job: its result.
    Different ending: undo at once, then do what you really said."""
    result = running.result()
    found = match(words)
    if found and found[0] == template:
        return result
    if result is not None and not undo(template):
        return res.failed("I started early and could not undo it, so please check.", "undo_failed",
                          say="I started too early and could not undo it, so please check.")
    return otherwise(words)
