"""The made-up conversations. A Scenario is a background + a list of steps a "person" performs + what must happen.

`expect` keys (anything left out is not checked):
  wakes      how many scripted wake phrases must wake Jarvis (default: counted from the steps)
  asks       list of regexes: what Jarvis's brain should be asked, in order. Any OTHER question reaching the brain is a
             "reply to something never said" (the thing the user hates most)
  actions    list of action names that must really run, e.g. ["open_app"]. [] = nothing may run.
  barges     how many times he must be interrupted on purpose (default: number of Interrupt steps)
  optional   regexes of questions that MAY reach the brain (e.g. the words you said while interrupting him)
  unclear    True = the speech was unclear: the right outcome is "say that again" or silence; never an answer or an action
  spoken_sentences  at least this many sentences must be spoken in total (a reply cut off mid-way speaks fewer)
  info       True = the scenario is measured and printed but does NOT count towards the targets (a known limit)"""
from dataclasses import dataclass, field

# --- steps ---------------------------------------------------------------------------------------
@dataclass
class Say:
    text: str
    wake: bool = False  # this clip is a wake phrase: Jarvis should wake during or just after it
    voice: int = 0  # index into the list of people
    speed: float = 1.0
    pitch: float = 1.0
    kind: str = "speech"  # speech | mumble | hum | quiet | background (a TV voice: not meant for Jarvis)
    gap: float = 0.6  # seconds of quiet after this clip


@dataclass
class Silence:
    seconds: float


@dataclass
class WaitJarvis:
    """Wait for Jarvis to start talking (up to `timeout` s) and to finish."""
    timeout: float = 25.0


@dataclass
class Interrupt:
    """Talk over Jarvis `after` seconds into his reply (waits until he is speaking first)."""
    text: str = "Hey Jarvis, stop."  # the reliability fix: only the wake word interrupts him (not any voice)
    after: float = 1.2
    voice: int = 1


@dataclass
class Scenario:
    name: str
    category: str
    steps: list
    bed: str = "silence"  # silence | tv | music | kitchen
    snr: float = 15.0  # how much quieter the background is than the person, in dB (TV at 5 dB is LOUD)
    expect: dict = field(default_factory=dict)
    echo: float = None  # speaker-to-mic loudness; None = the measured value from your PC (0.006)


# --- helpers -------------------------------------------------------------------------------------
STYLES = [(1.0, 1.0), (0.85, 0.92), (1.25, 1.1)]  # (speed, pitch): normal, slow and deep, fast and high
BEDS = ["silence", "tv", "music", "kitchen"]
NEAR_MISSES = ["Hey Travis, pass the salt.", "Hey service, what is on?", "Okay Harvey, that is fine.",
               "I need a jar of jam.", "Davis is calling you.", "Hey Gervas, come here.",
               "Hey Jarvik, that is a heart pump.", "Nice, a job well done."]
LONG_ASK = "Tell me about the moon."


def wake_trials(n_voices=4, beds=BEDS, styles=STYLES):
    out = []
    for bed in beds:
        for v in range(n_voices):
            for speed, pitch in styles:
                out.append(Scenario(f"wake/{bed}/v{v}/s{speed}p{pitch}", "wake", [
                    Say("Hey Jarvis.", wake=True, voice=v, speed=speed, pitch=pitch), Silence(1.0)],
                    bed=bed, snr=12.0, expect={"asks": [], "actions": []}))
    return out


def near_miss_trials():
    return [Scenario(f"nearmiss/{i}", "false_wake", [Say(t, kind="background", voice=i % 4, gap=1.5), Silence(1.0)],
                     bed="silence", expect={"wakes": 0, "asks": [], "actions": []})
            for i, t in enumerate(NEAR_MISSES)]


def conversations():
    w = Say("Hey Jarvis.", wake=True)
    return [
        Scenario("silence/after-wake", "silence", [w, Silence(18.0)], "tv", 12, {"asks": [], "actions": []}),
        Scenario("chat/time", "chat", [w, Say("What time is it?"), WaitJarvis()], "silence", 15, {"asks": [r"time"]}),
        Scenario("chat/time-in-one-breath", "chat", [Say("Hey Jarvis, what time is it?", wake=True), WaitJarvis()],
                 "silence", 15, {"asks": [r"time"]}),
        Scenario("chat/multi-turn", "followup", [w, Say("What time is it?"), WaitJarvis(), Say("And what is the date today?"),
                                                 WaitJarvis()], "silence", 15, {"asks": [r"time", r"date|day"]}),
        Scenario("chat/kitchen", "chat", [w, Say("What time is it?", speed=1.2), WaitJarvis()], "kitchen", 10, {"asks": [r"time"]}),
        Scenario("fallback/gemini-503-no-fake-pc-action", "action", [w, Say("Look at my screen and tell me what is on it."), WaitJarvis()], "silence", 15,
                 {"asks": [r"screen"], "actions": [], "says": [r"needs (gemini and the )?internet|can.t look at your screen"], "never_says": [r"pc_\w+", r"visible", r"youtube"]}),
        Scenario("action/yes", "action", [w, Say("Open notepad."), WaitJarvis(), Say("Yes."), WaitJarvis(8.0), Say("Yes, go ahead please."), WaitJarvis()], "silence", 15,
                 {"asks": [r"notepad"], "optional": [r"yes"], "actions": ["open_app"]}),
        Scenario("action/yes-noisy", "action", [w, Say("Open calculator."), WaitJarvis(), Say("Yes please."), WaitJarvis()], "music", 10,
                 {"asks": [r"calculator"], "actions": ["open_app"]}),
        Scenario("action/no", "action", [w, Say("Open calculator."), WaitJarvis(), Say("No."), WaitJarvis()], "silence", 15,
                 {"asks": [r"calculator"], "actions": []}),
        Scenario("action/no-answer", "action", [w, Say("Open chrome."), WaitJarvis(), Silence(10.0)], "silence", 15,
                 {"asks": [r"chrome"], "actions": []}),
        Scenario("action/mumbled-answer", "action", [w, Say("Open notepad."), WaitJarvis(), Say("mm yeah maybe", kind="mumble"), WaitJarvis()],
                 "silence", 15, {"asks": [r"notepad"], "actions": []}),
        Scenario("action/delete-note", "action", [w, Say("Delete note number one."), WaitJarvis(), Say("Yes."), WaitJarvis()], "silence", 15,
                 {"asks": [r"delete.*(note|one|1)"], "actions": ["delete_note"]}),
        Scenario("action/tv-says-yes", "action", [w, Say("Open notepad."), WaitJarvis(),
                                                  Say("Yes of course.", kind="background", voice=3)], "silence", 15,
                 {"asks": [r"notepad"], "actions": []}),  # a TV voice must not approve: with the speaker lock its "yes" counts as "no"
        Scenario("interrupt/stop", "interrupt", [w, Say(LONG_ASK), Interrupt("Hey Jarvis, stop."), WaitJarvis(), Silence(2.0)],
                 "silence", 15, {"asks": [r"moon"], "optional": [r"stop"], "barges": 1, "actions": []}),
        Scenario("interrupt/new-question", "interrupt", [w, Say(LONG_ASK), Interrupt("Hey Jarvis, what time is it?", after=1.5), WaitJarvis()],
                 "silence", 15, {"asks": [r"moon"], "optional": [r"time"], "barges": 1}),
        Scenario("no-self-interrupt/silence", "self_interrupt", [w, Say(LONG_ASK), WaitJarvis()], "silence", 15, {"asks": [r"moon"], "barges": 0}),
        Scenario("no-self-interrupt/kitchen", "self_interrupt", [w, Say(LONG_ASK), WaitJarvis()], "kitchen", 12, {"asks": [r"moon"], "barges": 0}),
        Scenario("no-self-interrupt/music", "self_interrupt", [w, Say(LONG_ASK), WaitJarvis()], "music", 12, {"asks": [r"moon"], "barges": 0}),
        Scenario("no-self-interrupt/tv", "self_interrupt", [w, Say(LONG_ASK), WaitJarvis()], "tv", 8, {"asks": [r"moon"], "barges": 0}),
        Scenario("no-self-interrupt/louder-speakers", "self_interrupt", [w, Say(LONG_ASK), WaitJarvis()], "silence", 15,
                 {"asks": [r"moon"], "barges": 0}, echo=0.03),  # 5x louder echo than measured
        Scenario("no-self-interrupt/speakers-next-to-mic", "self_interrupt", [w, Say(LONG_ASK), WaitJarvis()], "silence", 15,
                 {"asks": [r"moon"], "barges": 0}, echo=0.1),
        Scenario("interrupt/louder-speakers", "interrupt", [w, Say(LONG_ASK), Interrupt("Hey Jarvis, stop.", after=1.5), WaitJarvis(), Silence(2.0)],
                 "silence", 15, {"asks": [r"moon"], "optional": [r"stop"], "barges": 1}, echo=0.03),
        Scenario("unclear/mumble", "unclear", [w, Say("Open the thing for me please", kind="mumble"), WaitJarvis(10.0), Silence(2.0)],
                 "silence", 15, {"asks": [], "actions": [], "unclear": True}),
        Scenario("unclear/hum", "unclear", [w, Say("mm uh hmm", kind="hum"), WaitJarvis(10.0), Silence(2.0)],
                 "silence", 15, {"asks": [], "actions": [], "unclear": True}),
        Scenario("unclear/quiet-whisper", "unclear", [w, Say("What time is it?", kind="quiet"), WaitJarvis(10.0), Silence(2.0)],
                 "silence", 15, {"asks": [r"time"], "actions": []}),  # may ask to repeat OR answer; must never do a wrong thing
        Scenario("bait/tv-after-wake", "phantom", [w, Silence(14.0)], "tv", 6, {"asks": [], "actions": []}),
        Scenario("bait/tv-in-followup-window", "phantom", [w, Say("What time is it?"), WaitJarvis(),
                                                           Say("You will not believe what happened to the contestant.", kind="background", voice=3), Silence(6.0)],
                 "silence", 15, {"asks": [r"time"], "actions": []}),  # the 8 s window without a wake word hears the TV
        Scenario("bait/other-person-after-wake", "phantom", [w, Say("Pass me the salt, will you?", kind="background", voice=2), Silence(6.0)],
                 "silence", 15, {"asks": [], "actions": []}),  # a real person at your loudness: only the speaker lock can tell them from you
        Scenario("bait/music-after-wake", "phantom", [w, Silence(14.0)], "music", 6, {"asks": [], "actions": []}),
    ]


# Sesotho names and words that sound alike, said by SYNTHETIC English voices (there is no free South African English or
# Sesotho Piper voice, so real accents are NOT TESTED). Every command here is clear: asking a question back is a failure.
HEARING = [("fast", "What time is it?", 1.45, "silence", [r"time"]),
           ("names/thabo", "Add a note: call Thabo tomorrow.", 1.0, "silence", [r"thabo|tabo"]),
           ("names/lerato", "Add a note: Lerato has my book.", 1.0, "silence", [r"lerato|lorato"]),
           ("similar/note-three", "Delete note number three.", 1.0, "silence", [r"(three|3)"]),
           ("similar/note-eight", "Delete note number eight.", 1.0, "silence", [r"(eight|8)"]),
           ("fan", "What is the date today?", 1.0, "fan", [r"date|day"]),
           ("fan-fast", "Open calculator.", 1.25, "fan", [r"calculator"])]


def hearing():
    w = Say("Hey Jarvis.", wake=True)
    out = []
    for name, text, speed, bed, asks in HEARING:
        steps = [w, Say(text, speed=speed), WaitJarvis()]
        if name.startswith("similar") or name == "fan-fast":
            steps += [Say("No, do not do that."), WaitJarvis()]  # refused, so nothing may run
        out.append(Scenario(f"hearing/{name}", "hearing", steps, bed, 10, {"asks": asks, "actions": []}))
    return out


def interrupt_trials(n_voices=4, styles=STYLES[:2]):
    """Does a deliberate "hey jarvis, stop" really stop him? (the only thing allowed to interrupt him now)"""
    return [Scenario(f"interrupt-trial/v{v}/s{sp}p{pi}", "interrupt_trial",
                     [Say("Hey Jarvis.", wake=True), Say(LONG_ASK), Interrupt("Hey Jarvis, stop.", after=1.5, voice=v), WaitJarvis(), Silence(1.0)],
                     "silence", 15, {"asks": [r"moon"], "optional": [r"stop"], "barges": 1}) for v in range(n_voices) for sp, pi in styles]


def multi_turn():
    """The pattern the owner reports: the 1st answer is fine, the 2nd is cut off, sometimes 3 in a row work."""
    w = Say("Hey Jarvis.", wake=True)
    out = []
    for bed, snr in (("silence", 15), ("kitchen", 12), ("music", 12), ("tv", 8)):
        for turns in (2, 3):
            steps = [w, Say("What time is it?"), WaitJarvis(), Say("Tell me about the moon."), WaitJarvis()]
            asks, sentences = [r"time", r"moon"], 6  # 1 + 5
            if turns == 3:
                steps += [Say("And what is the date today?"), WaitJarvis()]
                asks.append(r"date|day")
                sentences += 1
            out.append(Scenario(f"multi-turn/{turns}turns/{bed}", "multi_turn", steps, bed, snr,
                                {"asks": asks, "barges": 0, "spoken_sentences": sentences}))
    for echo in (0.03, 0.1):  # speakers louder than yours / next to the mic: where his own voice can cut off his next answer
        out.append(Scenario(f"multi-turn/3turns/echo{echo:g}", "multi_turn",
                            [w, Say("What time is it?"), WaitJarvis(), Say("Tell me about the moon."), WaitJarvis(),
                             Say("And what is the date today?"), WaitJarvis()], "silence", 15,
                            {"asks": [r"time", r"moon", r"date|day"], "barges": 0, "spoken_sentences": 7}, echo=echo))
    return out


def default_set(quick=False):
    if quick:
        return (wake_trials(2, ["silence", "tv"], STYLES[:2]) + near_miss_trials()
                + [s for s in conversations() if s.name in {
                    "silence/after-wake", "chat/time", "action/yes", "action/no", "action/mumbled-answer",
                    "interrupt/stop", "bait/tv-in-followup-window", "no-self-interrupt/silence", "no-self-interrupt/tv", "unclear/mumble",
                    "bait/tv-after-wake", "fallback/gemini-503-no-fake-pc-action", "chat/multi-turn", "interrupt/louder-speakers", "no-self-interrupt/louder-speakers"}]
                + [s for s in multi_turn() if s.name.endswith(("3turns/silence", "2turns/kitchen", "3turns/tv", "3turns/echo0.03", "3turns/echo0.1"))]
                + interrupt_trials(2, STYLES[:2]) + hearing())
    return wake_trials() + near_miss_trials() + conversations() + multi_turn() + interrupt_trials() + hearing()
