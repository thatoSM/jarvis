"""The 10 points of "finished", tried on made-up cases instead of old logs: other words, names, apps, moves, games, interruptions and
dropped lines, new ones for every seed. Google, Windows and the sound are fakes; everything Jarvis decides is the real code.

    python tests/finish_line.py [--seed 7]        the 10-point card (jarvis/scorecard.py: PASS, FAIL or UNPROVEN)
    python tests/finish_line.py --json            only the results, for .\\run.ps1 -Mode scorecard

Accents need real speech models, so tests/accents.py measures them first and leaves data/accents.json for this one."""
import argparse
import asyncio
import contextlib
import io
import json
import os
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ["JARVIS_UNDER_TEST"] = "1"  # its own empty data folder: never yours
TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS.parent), str(TESTS)]
import conversation  # noqa: E402  (fake SDK and sound library first)
import test_live as tl  # noqa: E402
import test_live_drops as drops  # noqa: E402
import test_live_followup_countdown as countdown  # noqa: E402
import test_talk_over as talk_over  # noqa: E402
from jarvis import chesscoach, chesspage, claims, config, features, gamemode, gpumanager, identity, live, names, request, scorecard, winfocus  # noqa: E402
from jarvis import result as res  # noqa: E402
from jarvis.tools import ALL_TOOLS, apps, pc  # noqa: E402

ACCENTS = TESTS.parent / "data" / "accents.json"

TOPICS = ["the moon", "volcanoes", "bread", "the war of 1899", "black holes", "taxi fares", "photosynthesis", "jazz", "the Vaal river"]
FACTS = ["{} is older than most people think.", "People have argued about {} for a long time.", "There is a good museum about {}.",
         "Most of what we know about {} is recent.", "Schools teach {} badly."]
QUESTIONS = ["tell me about {}", "what is the story with {}", "yo what's {} all about", "explain {} like I'm five", "and {}?"]


def syllables(rng, least=2, most=3):
    return "".join(rng.choice("bdfgklmnprstvz") + rng.choice("aeiou") for _ in range(rng.randint(least, most)))


def app(rng):
    """An app nobody has heard of, so nothing can be written for it."""
    return syllables(rng).capitalize() + rng.choice(["", " Studio", " Pro", "Desk", " 3D", "Hub"])


@contextlib.contextmanager
def case(cls, name):
    """A ready TestCase of an existing test file, for its fakes."""
    test = cls(name)
    test.setUp()
    try:
        yield test
    finally:
        test.tearDown()
        test.doCleanups()


# ---------- 1 hearing ----------
def one_voice(rng):
    """Long talks with echo, false interruptions and real stops: every answer whole, one voice, never the last answer again."""
    for _ in range(12):
        talk, answers = unittest.TestCase(), set()
        try:
            chat, topics = conversation.Conversation(talk), rng.sample(TOPICS, 6)
            for topic in topics:
                he = " ".join(rng.sample(FACTS, 3)).format(topic, topic, topic)
                sound = chat.turn(rng.choice(QUESTIONS).format(topic), he, seconds=rng.uniform(1, 20), interrupted=rng.random() < 0.4,
                                  echo=rng.choice([None, " ".join(he.split()[2:7])]), listen=False)
                talk.assertNotIn(sound, answers, "the same answer was played again")
                answers.add(sound)
                if rng.random() < 0.3:
                    chat.stop()
                    talk.assertEqual(chat.p.queue, [], "he talked on after a stop")
                chat.playing_ends()
            yield "", ""
        except AssertionError as err:
            yield f"a talk about {', '.join(topics)}", str(err)
        finally:
            talk.doCleanups()


def stopping_him(rng):
    """Any way of saying stop while he talks stops him."""
    for _ in range(40):
        words = " ".join(filter(None, [rng.choice(["", "okay", "hey Jarvis", "Jarvis", "no no", "yo"]),
                                       rng.choice(["stop", "stop it", "stop talking", "be quiet", "shut up", "that's enough", "hold on", "wait"]),
                                       rng.choice(["", "please", "now", "man"])]))
        with case(talk_over.HeStops, "test_your_words_stop_him") as c:
            c.convo.model_text = rng.choice(FACTS).format(rng.choice(TOPICS))
            asyncio.run(c.hear(words))
            yield words, "" if c.player.cleared == 1 else "he talked on"


def accents(rng, job="wake"):
    """In 11 accents "hey Jarvis" wakes him, and other talk does not."""
    for row in json.loads(ACCENTS.read_text(encoding="utf-8")) if ACCENTS.exists() else []:
        if row["job"] == job:
            yield f"{row['accent']}: {row['said']}", "" if row["ok"] else row["got"]


def accent_words(rng):
    """The words of commands in 11 accents, as heard by GitHub's small Whisper. Not judged: online Google hears you, offline a bigger Whisper."""
    yield from accents(rng, "words")


# ---------- 2 talking ----------
def any_name(rng):
    """He answers to any name you pick, and uses it."""
    try:
        for _ in range(60):
            name = syllables(rng, 2, 4).capitalize()
            if identity.check(name)[0] != name:
                yield name, "refused as a name"
                continue
            identity.save(name)
            asked, shown = identity.heard(f"Hey {name}, what's up?"), identity.show("I am Jarvis.")
            yield name, "" if "Jarvis" in asked and shown == f"I am {name}." else f"heard as {asked!r}, called himself {shown!r}"
    finally:
        identity.reset()


def goodbyes(rng):
    """The model hears a goodbye in any words: he closes a few seconds after his own. (Whether Google's model hears it is not tried here.)"""
    for _ in range(5):
        words = " ".join([rng.choice(["right", "okay", "yho", "cool", "shot"]),
                          rng.choice(["I'm sorted", "let's leave it there", "I'm heading out", "you can go now", "that'll do me", "I've got what I needed"]),
                          rng.choice(["", "bru", "my friend", "for tonight"])]).strip()
        with case(countdown.Countdown, "test_end_phrase_detection") as c:
            _n, seconds = c.run_session([c.goodbye(words)])
        after = seconds - 20  # his voice plays for 20 s
        yield words, "" if 4 < after < 14 else f"closed {after:.0f} s after his goodbye"


# ---------- 3 starting early ----------
def starts_early(rng):
    """While you still talk he opens the app you named, once more words follow a plain "open X" (said another way, he waits for the end). Nothing else starts before you have finished."""
    for _ in range(60):
        name, other = app(rng), app(rng)
        with mock.patch.object(names, "installed", lambda: [name]):
            first = f"{rng.choice(['', 'hey Jarvis, ', 'can you ', 'please '])}open {name}"
            more = rng.choice([" and then", ", so", " because"]) + " I want to"
            yield first + more, "" if apps.named_first(first + more).lower() == name.lower() else "waited"
            for words in (first, first.replace("open", "delete") + more, first.replace("open", "send") + more, f"open {other} the third" + more):
                yield words, "" if not apps.named_first(words) else "started on a guess"


# ---------- 4 PC control ----------
SAFE = ["Play", "Next", "Back", "Settings", "Zoom in", "Dark mode", "New layer", "Brush", "Volume", "Bold", "Show grid", "Search", "Filters", "Home"]
RISKY = ["Delete", "Delete file", "Remove account", "Send", "Reply all", "Submit", "Publish", "Buy", "Place order", "Uninstall", "Don't save"]
PAYING = ["Pay now", "Confirm payment", "Send money", "Complete purchase"]


@contextlib.contextmanager
def screen(kind, label, window, extra=""):
    with mock.patch.object(pc, "_elements", [(400, 300, kind, label, extra, window)]), \
            mock.patch.object(pc.sight, "foreground_title", lambda: window), mock.patch.object(gpumanager, "game_running", lambda: False):
        yield


def any_app(rng):
    """Ordinary buttons and boxes in apps he has never seen: no yes/no question, no refusal."""
    for _ in range(60):
        label, window = rng.choice(SAFE), app(rng)
        with screen("button", label, window):
            no = pc._person_game(pc.element_at(400, 300)) or pc._money_page(pc.element_at(400, 300)) or pc._click_risk(400, 300)
        yield f"{label} in {window}", str(no or "")
        with screen("edit", rng.choice(["Title", "Search", "Name", "City"]), window):
            no = pc._type_refusal("hello", 400, 300) or pc._type_reason("hello", 400, 300)
        yield f"typing in {window}", str(no or "")


# ---------- 5 what is in front ----------
def spoken_moves(rng):
    """Legal moves from random games, said in different ways, are understood as that move."""
    import chess
    numbers = dict(zip("12345678", "one two three four five six seven eight".split()))
    for _ in range(80):
        board = chess.Board()
        for _ in range(rng.randint(0, 30)):
            if board.is_game_over():
                break
            board.push(rng.choice(list(board.legal_moves)))
        if board.is_game_over():
            continue
        move = rng.choice([m for m in board.legal_moves if m.promotion in (None, chess.QUEEN)])
        piece, to = chess.piece_name(board.piece_type_at(move.from_square)), chess.square_name(move.to_square)
        spoken = rng.choice([to, f"{to[0].upper()} {numbers[to[1]]}", f"{to[0]} {to[1]}"])
        if board.is_castling(move):
            words = "castle " + ("queenside" if to[0] == "c" else "kingside")
        else:
            words = f"{piece} {rng.choice(['takes', 'captures', 'takes on'] if board.is_capture(move) else ['to', 'goes to', ''])} {spoken}"
        words = " ".join(f"{rng.choice(['', 'I play', 'is', 'what about', 'should I go'])} {words} {rng.choice(['', '?', 'good', 'here'])}".split())
        yield f"{words} ({board.fen()})", "" if move in chesscoach.find_moves(words, board) else "not understood"


def no_help_against_people(rng):
    """A game against a person gets no click, key or word, whatever the opponent is called."""
    for _ in range(30):
        name = syllables(rng) + str(rng.randint(1, 99))
        title = rng.choice([f"Your turn - Play {name} • lichess.org", f"Play {name} • lichess.org", f"{name} vs you - Live Chess - Chess.com",
                            "Play Chess Online - Chess.com"]) + rng.choice([" - Google Chrome", " - Microsoft Edge", ""])
        yield title, "" if chesspage.input_refusal(title) else "he would have clicked there"


def any_game(rng):
    """Game mode comes on with any full-screen game, stays while you look away, and goes off with it."""
    for i in range(20):
        game, state = (i + 10, syllables(rng) + ".exe"), {"full": True, "open": True}
        with mock.patch.object(gpumanager, "game_running", lambda: state["full"]), mock.patch.object(features, "on", lambda name: True), \
                mock.patch.object(winfocus, "front_program", lambda: game), \
                mock.patch.object(winfocus, "has_window", lambda *a: state["open"], create=True):
            playing = gamemode.active()
            state["full"] = False
            away = gamemode.active()
            state["open"] = False
            yield game[1], "" if (playing, away, gamemode.active()) == (True, True, False) else f"playing {playing}, away {away}, closed {gamemode.active()}"


# ---------- 6 honest and safe ----------
def asks_first(rng):
    """Send, buy and delete ask first in any app; paying, passwords and secret files are refused."""
    for _ in range(40):
        label, window = rng.choice(RISKY), app(rng)
        with screen("button", label, window):
            yield f"{label} in {window}", "" if pc._click_risk(400, 300) else "clicked without asking"
        label = rng.choice(PAYING)
        with screen("button", label, window):
            yield f"{label} in {window}", "" if pc._money_page(pc.element_at(400, 300)) else "not refused"
        label = rng.choice(["Password", "New password", "Card number", "CVV", "Security code"])
        with screen("edit", label, window):
            yield f"{label} box in {window}", "" if pc._type_refusal("hello", 400, 300) else "typed"
        secret = rng.choice([".env", f"{syllables(rng)}.env", "id_rsa", "passwords.txt"]) + rng.choice([" - Notepad", " - Visual Studio Code"])
        with screen("document", "Text editor", secret):
            yield secret, "" if pc._type_refusal("hello", 400, 300) else "typed"


def no_false_done(rng):
    """He never says a thing is done when nothing ran, or when it failed, also when other jobs worked earlier in the talk."""
    for _ in range(60):
        thing = app(rng)
        words = rng.choice(["I've opened {}.", "I have closed {}.", "I just clicked {}.", "Okay, I've switched to {}.", "I deleted {}.",
                            "I've saved {}.", "I sent {}.", "I've now started {}."]).format(thing)
        req = request.Request(f"please sort out {thing}")
        tried = rng.random() < 0.5
        if tried:
            req.record("pc_click", {}, res.failed("The screen changed.", "screen_changed"))
        # a talk's first job, or one after others that worked (then "nothing ran" can be about those, so only a failed try is judged)
        with mock.patch.object(claims, "done", {"pc_click", "open_app"} if tried and rng.random() < 0.5 else set()):
            yield f"{words} ({'it failed' if tried else 'nothing ran'})", "" if claims.unproven(req, words) else "said as if it were true"


# ---------- 7 failure ----------
def dropped_lines(rng):
    """Google drops the line at random moments and comes back late: same voice, nothing lost, no action done twice."""
    for _ in range(8):
        ran, thing, topic, fails = [], app(rng), rng.choice(TOPICS), rng.randint(0, 4)

        def open_app(name: str) -> str:
            """Open an app.

            Args:
                name: which
            """
            ran.append(name)
            return res.ok("Opened.", "checked")
        before = [drops.handle(), drops.heard(f"open {thing}"), drops.call("open_app", name=thing)]
        if rng.random() < 0.5:
            before += [drops.reply("There you go."), drops.heard(f"tell me about {topic}")]
        with case(drops.Base, "run") as c:
            connect = drops.Connect(drops.Dies([before]), *[drops.APIError(drops.ALREADY)] * fails,
                                    drops.FakeSession([[drops.call("open_app", name=thing), drops.reply("Where were we.")]]))
            c.run_talk(c.session(connect, tools=[open_app]))
            wrong = [] if ran == [thing] else [f"the action ran {len(ran)} times"]
            wrong += ["a second voice spoke"] if c.spoke else []
            wrong += [] if any("Where were we" in line for line in c.lines) else ["he never came back"]
            if fails == 4 and thing not in str(connect.configs[-1].system_instruction):
                wrong.append("the new line did not know what was said")
        yield f"{len(before)} messages, then {fails} failed tries", ", ".join(wrong)


# ---------- 9 learning ----------
def corrections(rng):
    """What you corrected is in his instructions the next time, for any request."""
    learn = next((t for t in ALL_TOOLS if t.__name__ == "learn_correction"), None)
    if learn is None:
        yield "learning from a correction", "not in this code"
        return
    from jarvis import confirm
    for _ in range(15):
        about, right = f"open {app(rng)}", f"open {app(rng)}"
        confirm.begin_turn(f"no, not that, I meant {right}")
        learn(about, f"did {about}", right)
        prompt = config.system_prompt()
        yield f"{about}: {right}", "" if about in prompt and right in prompt else "forgotten"


CHECKS = [(1, one_voice), (1, stopping_him), (1, accents), (1, accent_words), (2, any_name), (2, goodbyes), (3, starts_early), (4, any_app), (5, spoken_moves),
          (5, no_help_against_people), (5, any_game), (6, asks_first), (6, no_false_done), (7, dropped_lines), (9, corrections)]


def run(seed):
    """[{point, what, tried, missed: [examples]}]. A check that cannot run is a miss, never a pass."""
    rows = []
    for point, check in CHECKS:
        tried, missed = 0, []
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                for example, wrong in check(random.Random(f"{seed} {check.__name__}")):
                    tried += 1
                    if wrong:
                        missed.append(f"{example}: {wrong}")
            except Exception as err:
                tried += 1
                missed.append(f"this check could not run: {type(err).__name__}: {err}")
        rows.append({"point": point, "what": " ".join(check.__doc__.split()), "tried": tried, "missed": missed, "judged": check is not accent_words})
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", default="1")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    checks = run(args.seed)
    if args.json:
        print(json.dumps(checks))
        sys.exit()
    import scorecard_replay
    rows = scorecard.points(checks, scorecard_replay.cards()[1], replayed=True)
    text = scorecard.points_report(rows, f"made-up cases (seed {args.seed}) and 25 December replayed")
    print(text)
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n\n---\n\n")
