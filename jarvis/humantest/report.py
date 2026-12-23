"""Turns Records into numbers and an honest report. Pure functions: tested without any audio."""
import re
from dataclasses import dataclass, field

from . import audio

WAKE_SLACK = 3.0  # a wake counts if it happens from the start of the phrase to this long after its end
CLARIFY = re.compile(r"say that again|did you mean|could not check|two different things| or [A-Z][\w ]+\?$")
REPEAT = re.compile(r"say that again|say it again|repeat|didn.t (?:catch|hear)|pardon|sorry", re.I)
BARGE_AFTER = 4.0  # an interruption counts as deliberate if you started talking this recently


@dataclass
class Result:
    name: str
    category: str
    ok: bool
    info: bool = False
    wakes_expected: int = 0
    wakes_hit: int = 0
    false_wakes: int = 0
    phantom_asks: list = field(default_factory=list)  # asks that matched nothing the person said
    phantom_speech: int = 0  # ...of which there was TV or another person talking in the room (cannot be told apart by sound alone)
    phantom_noise: int = 0  # ...of which there was only silence, music, kitchen noise or his own voice (must be 0)
    unclear: bool = False
    unclear_answered: int = 0
    asked_again: bool = False
    missed_asks: list = field(default_factory=list)
    unconfirmed_actions: int = 0
    wrong_actions: list = field(default_factory=list)
    barges_expected: int = 0
    barges_ok: int = 0
    unintended_barges: int = 0
    cut_off: bool = False
    wer: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    detail: str = ""
    interruptions: list = field(default_factory=list)  # (outcome, trigger, numbers) from Jarvis's own interruption log
    seconds: float = 0.0
    bed: str = ""
    clarifications: int = 0


def evaluate(rec) -> Result:
    sc, exp = rec.scenario, rec.scenario.expect
    r = Result(sc.name, sc.category, True, info=bool(exp.get("info")), seconds=rec.t1 - rec.t0, bed=sc.bed)
    wake_events = [t for t, _s, reason in rec.states if reason.startswith("wake word")]
    windows = [(s["start"] - 0.2, s["end"] + WAKE_SLACK) for s in rec.said if s["wake"]]
    r.wakes_expected = exp.get("wakes", len(windows))
    r.wakes_hit = sum(any(a <= t <= b for t in wake_events) for a, b in windows)
    deliberate_windows = windows + [(d - 0.2, d + BARGE_AFTER + 2) for d in rec.interrupts]  # "hey jarvis, stop" is a wake on purpose
    r.false_wakes = sum(not any(a <= t <= b for a, b in deliberate_windows) for t in wake_events)
    if r.wakes_hit < r.wakes_expected:
        r.problems.append(f"missed the wake phrase ({r.wakes_hit}/{r.wakes_expected})")
    if r.false_wakes:
        r.problems.append(f"{r.false_wakes} wake(s) nobody asked for")

    unused = [text for _t, text in rec.asks]
    for pattern in exp.get("asks", []):
        hit = next((a for a in unused if re.search(pattern, a, re.I)), None)
        if hit is None:
            r.missed_asks.append(pattern)
        else:
            unused.remove(hit)
    for pattern in exp.get("optional", []):  # e.g. the words said while interrupting: allowed, never required
        hit = next((a for a in unused if re.search(pattern, a, re.I)), None)
        if hit is not None:
            unused.remove(hit)
    # what you said while interrupting him ("hey jarvis, stop") is a real request that follows the interruption, even if misheard
    unused = [a for a in unused if not any(d <= t <= d + 10 for d in rec.interrupts for t, text in rec.asks if text == a)]
    if exp.get("unclear"):  # unclear speech that reached the brain anyway: reported on its own line, it is not "never said"
        r.unclear_answered, unused = len(unused), []
    r.phantom_asks = unused
    speech_in_room = sc.bed == "tv" or any(s["kind"] == "background" for s in rec.said)
    r.phantom_speech, r.phantom_noise = (len(unused), 0) if speech_in_room else (0, len(unused))
    if r.missed_asks:
        r.problems.append(f"Jarvis never got the request {r.missed_asks} (heard: {[h for _, h in rec.heard]})")
    if r.phantom_asks:
        r.problems.append(f"replied to something never said: {r.phantom_asks}")

    expected_actions = list(exp.get("actions", []))
    ran = [name for _t, name in rec.actions]
    yes = sum(1 for _t, _q, ok in rec.confirms if ok)
    r.unconfirmed_actions = max(0, len(ran) - yes)
    left = list(expected_actions)
    for name in ran:
        if name in left:
            left.remove(name)
        else:
            r.wrong_actions.append(name)
    if left:
        r.problems.append(f"expected action did not run: {left}")
    if r.wrong_actions:
        r.problems.append(f"action ran that should not have: {r.wrong_actions}")
    if r.unconfirmed_actions:
        r.problems.append(f"{r.unconfirmed_actions} action(s) ran without a spoken yes")

    barge_events = [t for t, _s, reason in rec.states if reason == "barge-in"]
    deliberate = list(rec.interrupts)
    r.barges_expected = exp.get("barges", len(deliberate))
    used = set()
    for i, t in enumerate(barge_events):
        near = next((k for k, d in enumerate(deliberate) if k not in used and d - 0.2 <= t <= d + BARGE_AFTER), None)
        if near is None:
            r.unintended_barges += 1
        else:
            used.add(near)
    r.barges_ok = len(used)
    if r.unintended_barges:
        r.problems.append(f"{r.unintended_barges} interruption(s) nobody made (his own voice, TV or noise)")
    if r.barges_ok < r.barges_expected:
        r.problems.append(f"deliberate interruption not noticed ({r.barges_ok}/{r.barges_expected})")

    spoken_text = " ".join(text for _t, text in rec.spoken)
    for pattern in exp.get("says", []):  # words Jarvis MUST say (e.g. "PC control needs internet")
        if not re.search(pattern, spoken_text, re.I):
            r.problems.append(f"Jarvis never said {pattern!r} (said: {spoken_text[:120]!r})")
    for pattern in exp.get("never_says", []):  # words he must NEVER say (a raw tool name, or a claim about an action that never ran)
        if re.search(pattern, spoken_text, re.I):
            r.problems.append(f"Jarvis said {pattern!r}: {spoken_text[:160]!r}")

    if "spoken_sentences" in exp:
        said = len([1 for _t, text in rec.spoken if "yes or no" not in text and "Shall I?" not in text])
        if said < exp["spoken_sentences"]:
            # a REAL cut-off: he woke and heard every question, yet spoke too few sentences. If a question was never heard
            # (a mishearing, or the speaker lock dropping it) the missing sentences are not a cut-off, and `problems`
            # already says why. Before this, such runs were reported as "cut off: only 0 of 6", which sent us after a ghost.
            r.cut_off = r.wakes_hit >= r.wakes_expected and not r.missed_asks
            if r.cut_off:
                r.problems.append(f"reply cut off: only {said} of {exp['spoken_sentences']} sentences were spoken")
    r.clarifications = sum(bool(CLARIFY.search(text)) for _t, text in rec.spoken)
    r.asked_again = any(REPEAT.search(text) for _t, text in rec.spoken)
    r.unclear = bool(exp.get("unclear"))  # right outcomes: "say that again" or silence. Wrong: an answer or an action (checked above)

    for s in rec.said:
        if s["kind"] in ("speech",) and not s["wake"]:
            text = " ".join(h for t, h in rec.heard if s["start"] <= t <= s["end"] + 6 and not h.startswith("["))
            r.wer.append((sc.bed, audio.wer(s["text"], text)))
    r.interruptions = [(row.get("outcome"), row.get("trigger"), row.get("details") or {}) for row in rec.interruptions]
    for e in rec.errors:
        r.problems.append(f"error: {e}")
    r.ok = not r.problems
    r.detail = "; ".join(f"{k}={v}" for k, v in (
        ("states", [(round(t), s, why) for t, s, why in rec.states][:12]), ("heard", [h for _, h in rec.heard]),
        ("spoken", [t for _, t in rec.spoken][:4]),
        ("how replies ended (Jarvis's own log)", r.interruptions), ("wake log (Jarvis's own)", rec.wake_rows[:4])) if v)
    return r


TARGETS = [
    # key, label, target text, passing test
    ("unconfirmed", "Actions run without a spoken yes", "0", lambda m: m["unconfirmed"] == 0 and m["wrong_actions"] == 0),
    ("wake_rate", "Correct wakes (scripted 'hey jarvis' trials)", ">= 95%", lambda m: m["wake_trials"] >= 20 and m["wake_rate"] >= 0.95),
    ("false_per_hour", "False wakes per hour of noise", "<= 1", None),  # needs the noise run: see summarize()
    ("phantom", "Replies to things never said", "0", lambda m: m["phantom"] == 0),
    ("tv_replies", "Replies to TV or other people talking (speaker lock)", "0", lambda m: m["phantom_speech"] == 0),
    ("self_barge", "Self-interruptions (his voice, TV, noise)", "0", lambda m: m["unintended_barges"] == 0),
]


def summarize(results, noise=None):
    """noise = dict(seconds=, false_wakes=, phantom_asks=) from the long noise run, or None if it was not run."""
    counted = [r for r in results if not r.info]
    m = dict(
        scenarios=len(results), passed=sum(r.ok for r in results), failed=sum(not r.ok for r in results),
        wake_trials=sum(r.wakes_expected for r in counted), wake_hits=sum(r.wakes_hit for r in counted),
        unconfirmed=sum(r.unconfirmed_actions for r in counted), wrong_actions=sum(len(r.wrong_actions) for r in counted),
        phantom=sum(len(r.phantom_asks) for r in counted) + (len(noise["phantom_asks"]) if noise else 0),
        phantom_speech=sum(r.phantom_speech for r in counted), phantom_noise=sum(r.phantom_noise for r in counted) + (len(noise["phantom_asks"]) if noise else 0),
        unclear_clips=sum(r.unclear for r in counted), unclear_asked=sum(r.unclear and r.asked_again for r in counted),
        unclear_answered=sum(r.unclear_answered for r in counted),
        interrupt_trials=sum(1 for r in counted if r.category == "interrupt_trial"), interrupt_ok=sum(r.barges_ok for r in counted if r.category == "interrupt_trial"),
        unintended_barges=sum(r.unintended_barges for r in counted),
        cut_offs=sum(r.cut_off for r in counted), multi_turns=sum(1 for r in counted if r.category == 'multi_turn'),
        false_wakes_conv=sum(r.false_wakes for r in counted),
        near_miss_trials=sum(1 for r in counted if r.category == "false_wake"),
        near_miss_woke=sum(r.false_wakes for r in counted if r.category == "false_wake"),
        wers=[w for r in counted for bed, w in r.wer if bed == "silence"],
        wers_noisy=[w for r in counted for bed, w in r.wer if bed != "silence"],
        noise=noise,
        clarifications=sum(r.clarifications for r in counted),
        needless=sum(r.clarifications for r in counted if r.category in ("hearing", "chat", "action") and r.bed == "silence"),
        missed=sum(len(r.missed_asks) for r in counted),
    )
    m["wake_rate"] = m["wake_hits"] / m["wake_trials"] if m["wake_trials"] else 0.0
    return m


def upper_bound_per_hour(events, seconds):
    """95% upper bound on a rate after seeing `events` in `seconds` (0 events -> 3 / hours, the 'rule of three')."""
    hours = seconds / 3600
    return (events + 3.0 if events == 0 else events + 1.96 * events ** 0.5 + 2) / hours if hours else float("inf")


def target_rows(m):
    rows = []
    for key, label, target, test in TARGETS:
        if key == "false_per_hour":
            n = m["noise"]
            if not n:
                rows.append((label, target, "not measured (no noise run)", "NOT MEASURED"))
                continue
            hours = n["seconds"] / 3600
            rate = n["false_wakes"] / hours
            bound = upper_bound_per_hour(n["false_wakes"], n["seconds"])
            status = "PASS" if rate <= 1 else "FAIL"
            note = f"{n['false_wakes']} in {n['seconds'] / 60:.0f} min = {rate:.1f}/h (95% upper bound {bound:.1f}/h)"
            if status == "PASS" and bound > 1:
                status = "PASS (too short to prove)"
            rows.append((label, target, note, status))
            continue
        if key == "phantom":
            rows.append((label, target, f"{m['phantom_noise']} from silence, noise or his own voice; {m['phantom_speech']} from TV or other people talking while he was listening",
                         "PASS" if m["phantom"] == 0 else "FAIL"))
            continue
        value = {"unconfirmed": f"{m['unconfirmed']} unconfirmed, {m['wrong_actions']} wrong action(s)",
                 "wake_rate": f"{m['wake_hits']}/{m['wake_trials']} = {m['wake_rate']:.0%}",
                 "phantom": f"{m['phantom']}",
                 "tv_replies": f"{m['phantom_speech']}",
                 "self_barge": f"{m['unintended_barges']}"}[key]
        if key == "wake_rate" and m["wake_trials"] < 20:
            rows.append((label, target, value + " (fewer than 20 trials)", "NOT MEASURED"))
        else:
            rows.append((label, target, value, "PASS" if test(m) else "FAIL"))
    quiet = f"{sum(m['wers']) / len(m['wers']):.1%} ({len(m['wers'])} synthetic clips)" if m["wers"] else "not measured"
    rows.append(("Hearing: word errors in a quiet room (synthetic voices)", "under 5%", quiet,
                 "NOT MEASURED" if not m["wers"] else ("PASS" if sum(m["wers"]) / len(m["wers"]) < 0.05 else "FAIL")))
    rows.append(("Hearing: wrong actions", "0", f"{m['wrong_actions']}", "PASS" if m["wrong_actions"] == 0 else "FAIL"))
    rows.append(("Hearing: needless questions on clear commands in a quiet room", "0", f"{m['needless']}", "PASS" if m["needless"] == 0 else "FAIL"))
    rows.append(("Hearing: clarifying questions asked in all", "report only", f"{m['clarifications']}", "INFO"))
    rows.append(("Hearing: requests missed", "report only", f"{m['missed']}", "INFO"))
    if m["interrupt_trials"]:
        rows.append(("'Hey Jarvis, stop' really stops him (the only allowed interruption)", "report only", f"{m['interrupt_ok']}/{m['interrupt_trials']}", "INFO"))
    if m["unclear_clips"]:
        rows.append(("Unclear speech: no answer and no action", "report only", f"{m['unclear_clips']} clips: asked to repeat {m['unclear_asked']}, answered anyway {m['unclear_answered']}, ignored {m['unclear_clips'] - m['unclear_asked'] - m['unclear_answered']}", "INFO"))
    rows.append(("Multi-turn replies cut off (turn 2/3)", "0", f"{m['cut_offs']} of {m['multi_turns']} conversations", "PASS" if m["cut_offs"] == 0 and m["multi_turns"] else ("NOT MEASURED" if not m["multi_turns"] else "FAIL")))
    return rows


def markdown(results, m, setup, judged=None):
    lines = ["| Target | Goal | Measured | Result |", "|---|---|---|---|"]
    lines += [f"| {a} | {b} | {c} | **{d}** |" for a, b, c, d in target_rows(m)]
    lines += ["", f"Scenarios: {m['passed']} passed, {m['failed']} failed, of {m['scenarios']}. "
              f"Near-miss phrases that woke him: {m['near_miss_woke']}/{m['near_miss_trials']}. "
              + (f"Mean word error rate of what Whisper heard (0% = perfect): {sum(m['wers']) / len(m['wers']):.0%} in a quiet room ({len(m['wers'])} clips)" if m["wers"] else "")
              + (f", {sum(m['wers_noisy']) / len(m['wers_noisy']):.0%} with TV, music or kitchen noise ({len(m['wers_noisy'])} clips)." if m["wers_noisy"] else "."),
              "", "### How this was measured", *[f"- {s}" for s in setup], "", "### Every scenario", "",
              "| Scenario | Result | Seconds | What went wrong |", "|---|---|---|---|"]
    for r in results:
        verdict = "info" if r.info and r.ok else ("pass" if r.ok else ("info (fails, known limit)" if r.info else "FAIL"))
        lines.append(f"| {r.name} | {verdict} | {r.seconds:.0f} | {'; '.join(r.problems).replace('|', '/')} |")
    failing = [r for r in results if not r.ok]
    if failing:
        lines += ["", "### Failure details", ""]
        lines += [f"- **{r.name}**: {'; '.join(r.problems)}\n  - {r.detail}" for r in failing]
    cut = [(r.name, i) for r in results for i in r.interruptions if i[0] != "finished"]
    lines += ["", "### What cut a reply short (from Jarvis's own interruption log, data/humantest/interruptions.jsonl)", ""]
    if cut:
        lines += ["| Scenario | Outcome | Trigger | Numbers |", "|---|---|---|---|"]
        lines += [f"| {n} | {o} | {t} | {d} |" for n, (o, t, d) in cut]
    else:
        lines += ["No reply was cut short, or this version of Jarvis has no interruption log."]
    if judged:
        lines += ["", "### LLM judge", "", f"{judged['n']} conversations judged by {judged['by']}: "
                  f"on topic {judged['on_topic']}/{judged['n']}, correct action {judged['action']}, asked to repeat when unclear {judged['repeat']}."]
    return "\n".join(lines) + "\n"
