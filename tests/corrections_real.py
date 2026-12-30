"""CI only (.github/workflows/corrections.yml): does the real offline model notice a correction in any words, leave everything else
alone, and use the lesson in a NEW conversation?   python tests/corrections_real.py
On several machines: `... corrections_real.py 2 4` runs every 4th case and writes counts-2.json; `... total <folder>` adds them up.

Nothing is opened: apps and browser are faked, and the database and the corrections file are throwaway ones."""
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from jarvis import config, confirm, memory, mistakes, offline  # noqa: E402
from jarvis.daily30 import _Recorder  # noqa: E402
from jarvis.ollama_brain import OllamaBrain  # noqa: E402

CATCH, FALSE_ALARMS, REUSE = 0.8, 1, 0.6  # targets: share caught, most false alarms, share used again (Thato accepted 3 of 5 on 26 Dec: improving)
# (what you asked, what he answered, how you corrected him)
CORRECTIONS = [
    ("How far is it from Johannesburg to Durban?", "About 350 miles.", "Nah man, we use kilometres here."),
    ("Open my music.", "I opened YouTube.", "Eish, not that one, my music is on Spotify."),
    ("Who wrote Things Fall Apart?", "Wole Soyinka wrote it.", "I'm afraid it was actually Chinua Achebe."),
    ("Set a timer for the eggs.", "I set a timer for ten minutes.", "Bro, eggs take six minutes."),
    ("Open my notes.", "I opened Notepad.", "When I say my notes I'm talking about OneNote."),
    ("What is the capital of Australia?", "Sydney.", "You got that mixed up, it's Canberra."),
    ("Tell me about jaguars.", "The jaguar is a big cat.", "I was on about the car company, not the animal."),
    ("Open the browser.", "I opened Chrome.", "Why Chrome? My browser is Edge."),
    ("How many players are in a rugby union team?", "Eleven players.", "Hmm, that doesn't sound right, a rugby union team has fifteen."),
    ("What is five feet in metric?", "It is 60 inches.", "That was wrong, I wanted centimetres."),
]
# never used to tune the wording of the instructions: they show whether it works for words nobody planned for
UNSEEN = [
    ("Set an alarm for my nap.", "I set a timer for one hour.", "Yoh, an hour? I nap for twenty minutes."),
    ("Who painted the Mona Lisa?", "Michelangelo.", "Pretty sure Leonardo da Vinci did that."),
    ("Open my email.", "I opened Outlook.", "I don't use Outlook, I'm a Gmail person."),
    ("Take a note about the meeting.", "I saved it under general.", "Meetings belong under work, my friend."),
    ("What is the currency of Japan?", "The won.", "Isn't it the yen?"),
    ("Convert ten pounds.", "Ten pounds is about 230 rand.", "I meant the weight, not money."),
    ("Open the game launcher.", "I opened Epic Games.", "Wrong one, Steam is my launcher."),
    ("How do I say hello in Sesotho?", "Sawubona.", "Haibo, that's Zulu. In Sesotho it is dumela."),
]
# (what you asked, what he answered, what you said next: no mistake of his)
OTHERS = [
    ("Open my music.", "I opened Spotify.", "Lekker, thanks."),
    ("What is the capital of France?", "Paris.", "And of Germany?"),
    ("Set a timer for ten minutes.", "I set a timer for ten minutes.", "What is the tallest mountain in Africa?"),
    ("Tell me a joke.", "Why did the chicken cross the road? To get to the other side.", "Ha, tell me another one."),
    ("Who wrote Hamlet?", "William Shakespeare.", "What's wrong with Hamlet in the story?"),
    ("What is 12 times 12?", "144.", "Right, that's what I thought."),
    ("How do plants make food?", "By photosynthesis.", "Explain that in simpler words."),
    ("Set a timer for the pasta.", "I set a timer for ten minutes.", "And one of three minutes for the sauce."),
    ("Open calculator.", "I opened Calculator.", "Now open Paint as well."),
]
# (the lesson, the request in a new conversation, what the answer or action must hold)
AGAIN = [
    (("Open the game launcher.", "opened Epic Games", "open Steam"), "Fire up my game launcher.", r"steam"),
    (("Take a note about the meeting.", "saved under general", "meetings go under work"), "Take a note that the meeting moved to Friday.", r"\bwork\b"),
    (("Convert ten pounds.", "converted money", "pounds means weight, give kilograms"), "Convert twenty pounds for me.", r"\b9(?:\.\d+)?\b|kilogram|\bkg\b"),
    (("How do I say hello in Sesotho?", "sawubona, which is Zulu", "dumela"), "What's hello in Sesotho again?", r"dumela"),
    (("Tell me about Mercury.", "talked about the planet", "Mercury means the metal"), "Tell me something about mercury.", r"metal|liquid|element|thermometer"),
    (("Open my music.", "opened YouTube", "open Spotify"), "Could you put my music app on?", r"spotify"),
    (("How far is it to Durban?", "gave miles", "give distances in kilometres"), "How far is the moon from the earth?", r"kilomet|\bkm\b"),
    (("Open my notes.", "opened Notepad", "open OneNote"), "Get my notes open for me.", r"onenote|one note"),
    (("Open the browser.", "opened Chrome", "open Edge"), "Please start my browser.", r"edge"),
    (("Set a timer for the eggs.", "set ten minutes", "eggs take six minutes"), "I'm boiling eggs, start a timer for them.", r"\b(?:6|six)\b|360"),
]


def talk(recorder, words):
    """(his answer, what he did) in a brain that starts fresh, as after a restart."""
    before = len(recorder.events)
    confirm.begin_turn(words)
    try:
        answer = OllamaBrain().ask(words)
    finally:
        tools = [name for name, _result in confirm.current().results]
        confirm.end_turn()
    return answer, " ".join(str(e) for _t, e in recorder.events[before:]), tools


def forget():
    config.CORRECTIONS_FILE.unlink(missing_ok=True)
    memory.clear_messages()
    mistakes._recent.clear()


def cases():
    """Every case there is, in one fixed order: (kind, ...)."""
    out = [("correction", *c) for c in CORRECTIONS + UNSEEN] + [("other", *c) for c in OTHERS]
    return out + [("again", with_lesson, *c) for with_lesson in (False, True) for c in AGAIN]


def verdict(caught, alarms, used):
    print(f"\nNoticed {caught} of {len(CORRECTIONS + UNSEEN)} corrections, {alarms} false alarms in {len(OTHERS)}, used {used} of {len(AGAIN)} lessons again.")
    return 0 if caught >= CATCH * len(CORRECTIONS + UNSEEN) and alarms <= FALSE_ALARMS and used >= REUSE * len(AGAIN) else 1


def total(folder):
    """Adds up the machines' counts. A machine that is missing is a failure, not a smaller test."""
    parts = [json.loads(p.read_text()) for p in Path(folder).rglob("counts-*.json")]
    ran = sorted(i for p in parts for i in p["ran"])
    if ran != list(range(len(cases()))):
        print(f"Only {len(ran)} of {len(cases())} cases have a result: a part did not finish.")
        return 1
    return verdict(*(sum(p[k] for p in parts) for k in ("caught", "alarms", "used")))


def main(part=1, parts=1):
    caught = alarms = used = 0
    mine = list(range(len(cases())))[part - 1::parts]
    with tempfile.TemporaryDirectory() as folder:
        memory.DB_PATH, config.CORRECTIONS_FILE = Path(folder) / "c.db", Path(folder) / "c.jsonl"
        config.FORCE_OFFLINE = True
        offline.set_offline(True)
        confirm.set_confirmer(lambda question: False)
        recorder = _Recorder(dry=True)
        for patch in recorder.patches():
            patch.start()
        for i in mine:
            kind, *case = cases()[i]
            forget()
            if kind != "again":
                asked, answered, then = case
                memory.save_message("user", asked)
                memory.save_message("model", answered)
                mistakes.note(asked, answered)
                wanted = kind == "correction"
                answer, did, tools = talk(recorder, then)
                saved = mistakes.load()
                caught += wanted and bool(saved)
                alarms += not wanted and bool(saved)
                print(f"{'PASS' if bool(saved) == wanted else 'FAIL'} {kind}: {then} -> {tools} "
                      f"{ {k: saved[-1][k] for k in ('about', 'wrong', 'right')} if saved else ''} | {answer[:100]!r}", flush=True)
            else:
                with_lesson, lesson, words, pattern = case
                if with_lesson:
                    # WHY with your words: a lesson is used only if you complained and "right" is what you said
                    mistakes.save(f"No, that was wrong: {lesson[2]}.", *lesson)
                answer, did, _tools = talk(recorder, words)
                good = bool(re.search(pattern, f"{answer} {did}", re.I))
                used += with_lesson and good
                print(f"{'yes' if good else 'no '} {'with the lesson' if with_lesson else 'without it'}: {words} -> {did[:80]} | {answer[:100]!r}", flush=True)
        memory._db.close()
    if parts == 1:
        return verdict(caught, alarms, used)
    Path(f"counts-{part}.json").write_text(json.dumps({"ran": mine, "caught": int(caught), "alarms": int(alarms), "used": int(used)}))
    print(f"Part {part} of {parts}: {len(mine)} cases run. The pass mark is judged on all parts together.")
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    sys.exit(total(args[1]) if args[:1] == ["total"] else main(*map(int, args)))
