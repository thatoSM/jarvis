"""Saved browser scripts: a job that worked is written down as its steps and next time runs with no model call at all.
Each step goes through the same tool, so the same yes/no questions are asked. If a step no longer fits the page the script is
dropped and the model does the job the slow way (and saves a new one).

A step names a control by its words, never by a number or a position. Words you typed become a blank ({text})."""
import json
import re

from .. import config, confirm, health, routines
from .. import result as res

REPLAYABLE = ("web_open", "web_click", "web_type", "web_press", "web_play", "web_look")
_ASKS_FOR_ANSWER = re.compile(r"\b(what|which|who|how|report|tell|read|find|check|show|list|compare|summari[sz]e)\b", re.I)


def path():
    return config.DATA_DIR / "browser-scripts.json"


def load() -> dict:
    try:
        return json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(jobs) -> None:
    health.write_json(path(), jobs)


def words_of(text) -> str:
    text = re.sub(r"^\W*(?:(?:ok|okay|hey jarvis|jarvis|please|can you|could you)\W+)*", "", (text or "").strip(), flags=re.I)
    return " ".join(text.lower().split()).strip(" .!?")


def compile_steps(words: str, steps, watched: bool = False):
    """(template, steps), or None when it must not be saved."""
    said = words_of(words)
    if not said or routines.SECRET.search(said):
        return None
    out, blank = [], None
    for step in steps:
        name, args = step["tool"], dict(step["args"])
        if name not in REPLAYABLE:
            continue  # reading the code or a picture changes nothing
        if any(routines.SECRET.search(str(v)) for v in args.values()):
            return None
        if name == "web_type" and not watched:
            typed = words_of(str(args.get("text", "")))
            if not typed or typed not in said or (blank and blank != typed):
                return None  # words you did not say may be private: never saved
            blank, args["text"] = typed, "{text}"
        if name == "web_look" and out and out[-1]["tool"] == "web_look":
            continue
        out.append({"tool": name, "args": args})
    # WHY it must start by opening a page: a script that depends on whatever happens to be open cannot be replayed
    while out and out[-1]["tool"] == "web_look":
        out.pop()
    if not out or out[0]["tool"] != "web_open":
        return None
    if _ASKS_FOR_ANSWER.search(said):
        out.append({"tool": "web_look", "args": {}})
    return (said.replace(blank, "{text}") if blank else said), out


def save(words: str, steps, watched: bool = False):
    """The saved name, or None. Never raises."""
    try:
        job = compile_steps(words, steps, watched)
        if job is None:
            return None
        template, steps = job
        jobs = load()
        jobs[template] = {"steps": steps}
        _write(jobs)
        print(f"(browser: saved a {len(steps)}-step script for {template!r})")
        return template
    except Exception as err:
        print(f"(browser: could not save the script: {type(err).__name__}: {err})")
        return None


def learn(req):
    """A request whose browser steps the fast model did itself (no web_task): keep them when all of them worked."""
    if req is None or req.stopped or not req.web_steps:
        return None
    names = {name for name, _result in req.results}
    if "web_task" in names or "web_find" in names or len(req.web_steps) < 2 or any(res.bad(r) for n, r in req.results if n.startswith("web_")):
        return None
    return save(req.words, req.web_steps)


def match(words, jobs=None):
    """(template, blank) for the script these words name exactly, else None."""
    said = words_of(words)
    for template in (load() if jobs is None else jobs):
        pattern = re.escape(template).replace(re.escape("{text}"), "(.+)")
        if found := re.fullmatch(pattern, said):
            return template, found[1] if found.groups() else ""
    return None


def run_steps(steps, blank: str = ""):
    """(results of the steps that worked, the failing Result or None)."""
    from . import tools
    done = []
    with tools.exact_names():
        for step in steps:
            args = {k: (blank if v == "{text}" else v) for k, v in step["args"].items()}
            value = res.of(getattr(tools, step["tool"])(**args))
            if value.status != res.OK and not (step["tool"] == "web_play" and value.status == res.UNCONFIRMED):
                return done, value
            done.append(value)
    return done, None


def forget(template: str) -> None:
    jobs = load()
    if jobs.pop(template, None) is not None:
        _write(jobs)


def replay(template: str, blank: str = ""):
    """Run a saved script. None = nothing was risked, so the model should do the job instead."""
    job = load().get(template)
    if not job:
        return None
    done, problem = run_steps(job["steps"], blank)
    if problem is None:
        say = done[-1].say if job["steps"][-1]["tool"] in ("web_look", "web_play") else "Done."
        return res.ok(str(done[-1]), "every saved step worked", say=say)
    if problem.status == res.REFUSED:
        return problem  # you said no, or it is never done: a model must not try another way
    print(f"(browser: step {len(done) + 1} of {template!r} differed: {problem.say})")
    forget(template)
    if confirm.current().asked:  # something was already sent or deleted with your yes: never start over
        return res.partial(f"I did {len(done)} of {len(job['steps'])} saved steps and then it differed. {problem}", "differs",
                           say="I got part of the way and then the page was different, so I stopped.")
    return None
