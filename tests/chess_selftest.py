"""Ten whole games against the coach, the way you use it: before every move a spoken-style sentence, then "why?".

    python tests/chess_selftest.py --spar FOLDER   your real Spar page (a local copy of its files) in Chromium
    python tests/chess_selftest.py --standin       a look-alike page in a real Chrome, read through Windows itself

For every move: the position read, the move understood, one answer (typically under 1 s, 95 in 100 under 1.5 s), "why?" an idea and not a list, and at the
end every label against a 5-second Stockfish search. Exit code 0 only if the first four are right every time, at least
90% of the labels are on the same level as the search's and at least 99% within one level. Speech itself is not tested here: that needs Google and your speakers."""
import argparse
import functools
import http.server
import json
import os
import random
import re
import shutil
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("JARVIS_DATA_DIR", tempfile.mkdtemp(prefix="chess-selftest-"))  # never your own data
if shutil.which("/usr/games/stockfish"):
    os.environ.setdefault("CHESS_ENGINE", "/usr/games/stockfish")
import chess  # noqa: E402
import chess.engine  # noqa: E402

from spar_title import spar_title  # noqa: E402
from jarvis import checkpoint, chesscoach, features, localcmd, sight  # noqa: E402

TITLE = "Opening repertoire drill"
MAX_OWN_MOVES = 60
# WHY levels: two Stockfish searches often swap "best" and "good" for one move, so only a change of level counts
LEVEL = {"brilliant": 0, "great": 0, "best": 0, "good": 0, "inaccuracy": 1, "mistake": 2, "blunder": 3, "missed win": 3}
TYPICAL, SLOW = 1.0, 1.5  # seconds: the typical answer, and what 95 in 100 must beat
SAME_LEVEL, WITHIN_ONE = 0.90, 0.99
GAMES = [("w", "start"), ("b", "start"), ("w", "winit"), ("b", "winit"), ("w", "line"),
         ("b", "line"), ("w", "start"), ("b", "start"), ("w", "start"), ("b", "start")]
NATO = {"b": "be", "c": "see", "d": "dee", "g": "gee"}
NUMBERS = ["", "one", "two", "three", "four", "five", "six", "seven", "eight"]
# endgames for the stand-in page's "Win it" games (the real page brings its own)
WINIT_FENS = {"w": "6k1/pp3ppp/8/8/8/2N5/PP3PPP/3B2K1 w - - 0 30", "b": "3b2k1/pp3ppp/2n5/8/8/8/PP3PPP/6K1 b - - 0 30"}


# ---------- how you say it ----------
def spoken_square(square: str) -> str:
    return f"{NATO.get(square[0], square[0])} {NUMBERS[int(square[1])]}"


def sentence(board, move, index: int):
    """(words, which way of saying it). Every way names one legal move."""
    if board.is_castling(move):
        side = "queen side" if chess.square_file(move.to_square) == 2 else "king side"
        return f"my move is castle {side}", "castle"
    piece = chess.piece_name(board.piece_type_at(move.from_square))
    start, to = chess.square_name(move.from_square), chess.square_name(move.to_square)
    twins = [m for m in board.legal_moves if m.to_square == move.to_square
             and board.piece_type_at(m.from_square) == board.piece_type_at(move.from_square) and m.from_square != move.from_square]
    who = f"{piece} on {start}" if twins else piece
    verb = "takes" if board.is_capture(move) else "to"
    heard = "night" if piece == "knight" else piece
    ways = [
        ("my move is", f"my move is {who} {verb} {to}"),
        ("I played", f"Okay, I played {piece} on {start} {verb} {to}"),
        ("going to play", f"I'm going to play {who} {verb} {to}"),
        ("misheard words", f"my move is {heard if not twins else heard + ' on ' + start} {verb} {spoken_square(to)}"),
        ("thinking of", f"I am thinking of {who} {verb} {to}"),
        ("because", f"I want to play {who} {verb} {to} because it helps in the centre"),
        ("coach my move", f"coach my move, {piece} from {start} {verb} {to}"),
        ("I'd play", f"I'd play {who} {verb} {to}"),
    ]
    if piece == "pawn" and board.is_capture(move):
        ways.append(("b takes c3", f"my move is {start[0]} takes {to}"))
    if piece == "pawn" and not board.is_capture(move) and \
            sum(1 for m in board.legal_moves if m.from_square % 8 == move.from_square % 8
                and board.piece_type_at(m.from_square) == chess.PAWN) == 1:
        ways.append(("push the pawn", f"I'm going to push the {start[0]} pawn"))
    name, words = ways[-1] if len(ways) > 8 and index % 3 == 0 else ways[index % len(ways)]
    if move.promotion and move.promotion != chess.QUEEN:  # a queen goes without saying
        extra = f" making a {chess.piece_name(move.promotion)}"
        words = words.replace(" because", extra + " because") if " because" in words else words + extra
    return words, name


# ---------- the pages ----------
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve(folder):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


class RealSpar:
    """Your own page. It picks the openings, plays the opponent and prints the move list; this only clicks your moves."""
    name = "your real Spar page in Chromium"

    def __init__(self, folder):
        from playwright.sync_api import sync_playwright
        self.server, url = serve(folder)
        self.play = sync_playwright().start()
        exe = "/opt/pw-browsers/chromium"
        self.browser = self.play.chromium.launch(**({"executable_path": exe} if os.path.exists(exe) else {}))
        self.page = self.browser.new_page(viewport={"width": 1400, "height": 1000})
        self.page.route(re.compile(r"^https://"), lambda route: route.abort())
        self.page.goto(url + "/index.html")
        self.page.wait_for_function("typeof spNew === 'function' && typeof WINIT !== 'undefined'", timeout=60000)
        self.page.get_by_text("Spar", exact=True).first.click()
        chesscoach.page = lambda fresh=False: (self.page.title(), "")  # the tab title is all Jarvis reads
        chesscoach.front = lambda: (1, self.page.title())  # the background watcher sees it as the window in front
        sight.foreground_title = lambda: self.page.title()

    def new_game(self, colour, kind):
        self.page.evaluate("""([colour, kind]) => {
            sp.token++; sfStop(); sp.state = 'idle';
            Object.assign(spPref, {elo: 1320, adapt: false, clk: 'off', pcol: colour, src: kind === 'start' ? 'start' : 'lines'});
            if (kind === 'winit') { spKind = 'line'; sp.nextWi = wiPool().find(w => w.col === colour && w.goal !== 'draw'); }
            if (kind === 'line') { spKind = 'win'; const id = spRepIds().concat(LINES.map(l => l.id)).find(i => colOf(i) === colour);
                selected.clear(); selected.add(id); sp.next = {lineId: id, v: null}; }
            sp.lastCol = colour === 'w' ? 'b' : 'w';
            spNew(false);
        }""", [colour, kind])
        self.wait()
        got = self.page.evaluate("({col: sp.col, winit: !!sp.wi})")
        assert got == {"col": colour, "winit": kind == "winit"}, f"the page started {got} for {colour} {kind}"

    def wait(self):
        self.page.wait_for_function("sp.state === 'over' || (sp.state === 'play' && sp.game.turn() === sp.col)", timeout=60000)

    def board(self):
        state = self.page.evaluate("({start: sp.startFen, ucis: sp.ucis, over: sp.state === 'over'})")
        board = chess.Board(state["start"]) if state["start"] else chess.Board()
        for uci in state["ucis"]:
            board.push_uci(uci)
        return board, state["over"]

    def move(self, move):
        self.page.evaluate("([f, t]) => spUser(f, t)", [chess.square_name(move.from_square), chess.square_name(move.to_square)])
        self.wait()

    def close(self):
        self.browser.close()
        self.play.stop()
        self.server.shutdown()


STANDIN = """<!doctype html><meta charset="utf-8"><title>Opening repertoire drill</title><body>
<div>Spar</div><div>Stockfish<br>10:00</div><div>You<br>10:00</div><div id="status"></div>
<button>Abandon and start the next game</button> <button>Replay this position</button> <button>Resign</button>
<div id="moves"></div><div>OPPONENT</div><div>Stockfish 1320 · 50 above your Spar rating (1333, settling: 1/10 games)</div>
<div>THIS GAME</div><div>Italian vs 3...Bc5 · you were +6.3 here on move 10</div><script>
async function draw(){ const s = await (await fetch('state.json', {cache: 'no-store'})).json();
  document.title = s.title; document.getElementById('status').textContent = s.status; document.getElementById('moves').innerHTML = s.moves; }
setInterval(draw, 100); draw();</script>"""


class StandIn:
    """A page laid out like the Spar page, in a real browser, read the way Jarvis reads it on your PC."""
    name = "a look-alike page in real Chrome, read through Windows"

    def __init__(self):
        from windows_uia_smoke import browser
        import subprocess
        from jarvis import winfocus
        from jarvis.tools import tabs  # noqa: F401
        self.folder = Path(tempfile.mkdtemp())
        (self.folder / "index.html").write_text(STANDIN, encoding="utf-8")
        self.stack, self.start = chess.Board(), None
        self._write()
        self.server, url = serve(self.folder)
        self.opponent = chess.engine.SimpleEngine.popen_uci(chesscoach.engine_path())
        self.opponent.configure({"Threads": 1, "UCI_LimitStrength": True, "UCI_Elo": 1320})
        self.process = subprocess.Popen([browser(), f"--user-data-dir={self.folder / 'profile'}", "--no-first-run",
                                         "--no-default-browser-check", "--disable-sync", "--new-window", "--start-maximized", url + "/index.html"])
        end = time.monotonic() + 60
        while not winfocus.focus(lambda t: "epertoire drill" in t, wait=1.0):
            assert time.monotonic() < end, "the page did not come to the front"
            time.sleep(1)
        time.sleep(3)

    def _write(self):
        start = self.start or chess.STARTING_FEN
        walk, out = chess.Board(start), f'<span>Start position: {start}</span><br>' if self.start else ""
        for index, move in enumerate(self.stack.move_stack):
            number = f"{walk.fullmove_number}. " if walk.turn else (f"{walk.fullmove_number}... " if index == 0 else "")
            out += number + walk.san(move) + " "
            walk.push(move)
        title = spar_title(self.stack.move_stack, self.start, self.stack.is_game_over(), browser="")
        text = json.dumps({"status": "Your move.", "moves": out, "title": title})
        (self.folder / "state.tmp").write_text(text, encoding="utf-8")
        for _ in range(50):
            try:
                (self.folder / "state.tmp").replace(self.folder / "state.json")
                return
            except PermissionError:
                time.sleep(0.02)  # the browser is reading it

    def _reply(self):
        if not self.stack.is_game_over():
            self.stack.push(self.opponent.play(self.stack, chess.engine.Limit(time=0.05)).move)

    def new_game(self, colour, kind):
        self.start = WINIT_FENS[colour] if kind == "winit" else None
        self.stack = chess.Board(self.start or chess.STARTING_FEN)
        if kind == "line":
            for san in ("e4", "c5", "Nf3", "d6") if colour == "w" else ("d4", "Nf6", "c4", "g6", "Nc3"):
                self.stack.push_san(san)
        if self.stack.turn != (colour == "w"):
            self._reply()
        self._write()
        time.sleep(0.6)

    def board(self):
        return self.stack.copy(), self.stack.is_game_over()

    def move(self, move):
        self.stack.push(move)
        self._reply()
        self._write()
        time.sleep(0.4)  # the page redraws

    def close(self):
        import subprocess
        subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"], capture_output=True)
        self.opponent.quit()
        self.server.shutdown()


# ---------- the games ----------
def say(words):
    began = time.monotonic()
    reply = localcmd.try_local(words)
    text = "" if reply is None else checkpoint.local(reply)
    return reply, text, time.monotonic() - began


def choose(picker, board, rng):
    """Mostly good moves with some ordinary and bad ones, so every label turns up and the games finish."""
    lines = picker.analyse(board, chess.engine.Limit(depth=8), multipv=4)
    roll = rng.random()
    if roll < 0.08:
        return rng.choice(list(board.legal_moves))
    if roll < 0.30:
        return rng.choice(lines)["pv"][0]
    return lines[0]["pv"][0]


def think(seconds):
    """What the watcher does while you look at the board."""
    end = time.monotonic() + seconds
    while time.monotonic() < end and chesscoach.step():
        pass


def why_problem(text):
    text = re.sub(r"^I looked deeper: .*? because it [^.]*\. ", "", text or "")  # a changed best move is said first
    if not text or "cannot" in text.lower():
        return f"no idea given: {text!r}"
    if len(re.findall(r"[.!?](?:\s|$)", text)) > 2 or "main line" in text.lower() or ", then " in text:
        return f"reads like a list: {text!r}"
    return ""


def play(page, number, colour, kind, picker, rng, args, records, problems, save):
    page.new_game(colour, kind)
    path, beside = chesscoach.engine_path(), ThreadPoolExecutor(1)
    for own in range(args.moves):
        board, over = page.board()
        if over or board.is_game_over():
            break
        move = choose(picker, board, rng)
        words, way = sentence(board, move, (number - 1) * 3 + own)
        task = {"start": board.root().fen(), "ucis": [m.uci() for m in board.move_stack], "mine": move.uci()}
        checking = beside.submit(check, (task, path, args.check))  # the 5 s search runs while you "look at the board"
        began = time.monotonic()
        think(args.think)
        time.sleep(max(0.0, args.think - (time.monotonic() - began)))
        truth = checking.result()
        chesscoach._last.update(at=0.0, board=None, mine=None, info=None, scores=None)
        ready = (chesscoach._engine["it"] is not None, board.fen() in chesscoach._cache)  # why a slow one was slow
        reply, text, took = say(words)
        where = f"game {number} ({'White' if colour == 'w' else 'Black'}, {kind}) move {board.fullmove_number} {board.san(move)}: {words!r}"
        row = {"game": number, "way": way, "position": False, "move": False, "fast": took < 1.0, "took": took, "why": False,
               **task, "fen": board.fen(), "san": board.san(move), "where": where, "text": text, "label": None,
               "checked": truth["label"], "near": truth["near"], "best": truth["best"], "check_scores": [truth["best_cp"], truth["mine_cp"]], "coach_scores": None}
        seen = chesscoach._last["board"]
        if seen is not None:
            row["position"] = seen.board_fen() == board.board_fen() and seen.turn == board.turn and \
                seen.castling_rights == board.castling_rights
            row["move"] = chesscoach._last["mine"][0] == move
        records.append(row)
        if not (row["position"] and row["move"]):
            problems.append(f"{where} -> {text!r} (position {board.fen()})")
        else:
            row["label"] = chesscoach._last["info"]
            row["coach_scores"] = [pawns(score) for score in reversed(chesscoach._last["scores"])]  # (best, yours)
            if not (reply.own_voice and text):
                problems.append(f"{where}: not one answer in the coach's voice")
            row["ready"] = ready
            _, idea, _ = say("why?")
            wrong = why_problem(idea)
            row["why"] = not wrong
            if wrong:
                problems.append(f"{where}: why -> {wrong}")
        if row["label"] != row["checked"]:
            print(f"label {row['label']!r} {row['coach_scores']}, {args.check:g} s says {row['checked']!r} {row['check_scores']}: {where}", flush=True)
        save()
        page.move(move)
    beside.shutdown()
    board, _ = page.board()
    result = board.result() if board.is_game_over() else "stopped or resigned"
    print(f"game {number}: {'White' if colour == 'w' else 'Black'} {kind}, {board.fullmove_number} moves, {result}", flush=True)


# ---------- the labels, checked at 5 seconds ----------
def pawns(score) -> float:
    return score.score(mate_score=10000) / 100


def check(task):
    """The same label rules on a 5-second search."""
    record, path, seconds = task
    board = chess.Board(record["start"])
    for uci in record["ucis"]:
        board.push_uci(uci)
    move = chess.Move.from_uci(record["mine"])
    with chess.engine.SimpleEngine.popen_uci(path) as engine:
        infos = engine.analyse(board, chess.engine.Limit(time=seconds), multipv=2)
        lines = [(i["pv"][0], i["score"].pov(board.turn), i["pv"]) for i in infos]
        found = next((line for line in lines if line[0] == move), None)
        if found is None:
            pair = engine.analyse(board, chess.engine.Limit(time=seconds), multipv=2, root_moves=[lines[0][0], move])
            both = {i["pv"][0]: (i["pv"][0], i["score"].pov(board.turn), i["pv"]) for i in pair}
            found, lines = both[move], [both[lines[0][0]]] + lines[1:]
    near = set()  # the labels this move would get if its score were up to 0.1 pawns different
    for shift in range(-10, 11, 2):
        score = found[1] if found[1].is_mate() else chess.engine.Cp(found[1].score() + shift)
        near.add(chesscoach.label(board, move, lines, score, found[2]))
    return {"label": chesscoach.label(board, move, lines, found[1], found[2]), "near": sorted(near), "best": board.san(lines[0][0]),
            "best_cp": pawns(lines[0][1]), "mine_cp": pawns(found[1])}


# ---------- adding up ----------
def summary(records, problems, numbers) -> bool:
    """The table over the games in `numbers`. True = the bar is met."""
    print("\n| game | moves | position right | move right | under 1 s | why ok | label agrees |\n|---|---|---|---|---|---|---|")
    for number in numbers:
        colour, kind = GAMES[number - 1]
        rows = [r for r in records if r["game"] == number]
        print(f"| {number} {'White' if colour == 'w' else 'Black'} {kind} | {len(rows)} | {sum(r['position'] for r in rows)} | "
              f"{sum(r['move'] for r in rows)} | {sum(r['fast'] for r in rows)} | {sum(r['why'] for r in rows)} | "
              f"{sum(r['label'] == r['checked'] for r in rows)} |")
    total = len(records)
    agreed = sum(r["label"] == r["checked"] for r in records)
    positions, moves = sum(r["position"] for r in records), sum(r["move"] for r in records)
    gaps = [abs(LEVEL[r["label"]] - LEVEL[r["checked"]]) if r["label"] else 9 for r in records]
    same, near = sum(g == 0 for g in gaps), sum(g <= 1 for g in gaps)
    why, fast = sum(r["why"] for r in records), sum(r["fast"] for r in records)
    share = agreed / total if total else 0.0
    times = sorted(r["took"] for r in records) or [0.0]
    ways = sorted({r["way"] for r in records})
    border = [r for r in records if r["label"] != r["checked"] and r["label"] in r["near"]]
    for title, rows in (("on the border (within 0.1 pawns), NOT counted as agreeing", border),
                        ("clearly different", [r for r in records if r["label"] != r["checked"] and r not in border])):
        print(f"\nLabels {title}: {len(rows)}")
        for r in rows:
            print(f"  coach {r['label']!r} {r['coach_scores']}, check {r['checked']!r} {r['check_scores']} best {r['best']}: "
                  f"{r['where']} | {r['fen']}")
    for r in records:  # one slow answer on a shared test machine is not a fault; the typical one and 95 in 100 are judged below
        if not r["fast"]:
            print(f"WARNING slow: {r['where']}: took {r['took']:.2f}s (engine running, position got ready: {r.get('ready')})")
    for line in problems:
        print("PROBLEM", line)
    missing = [n for n in numbers if not any(r["game"] == n for r in records)]
    if missing:
        print(f"PROBLEM no results for game(s) {missing}")
    print(f"\nmoves asked: {total}, positions right: {positions}, moves right: {moves}, why ok: {why}, under 1 s: {fast}\n"
          f"labels on the same level: {same} ({same / max(1, total):.1%}, needs {SAME_LEVEL:.0%}), within one level: {near} "
          f"({near / max(1, total):.1%}, needs {WITHIN_ONE:.0%}), exact match: {agreed} ({share:.1%}, not judged)\n"
          f"slowest answer {times[-1]:.2f}s, typical {times[len(times) // 2]:.2f}s\nways of saying it ({len(ways)}): {', '.join(ways)}")
    typical, within = times[len(times) // 2], sum(t < SLOW for t in times)
    print(f"speed: typical {typical:.2f}s (needs under {TYPICAL:.1f}s), {within} of {total} under {SLOW}s (needs 95 in 100)")
    ok = bool(total) and not problems and not missing and positions == moves == why == total and typical < TYPICAL and within >= 0.95 * total \
        and same >= SAME_LEVEL * total and near >= WITHIN_ONE * total
    print("chess self-test:", "PASS" if ok else "FAIL")
    return ok


def add_up(folder) -> int:
    records, problems, finished = [], [], set()
    for file in sorted(Path(folder).rglob("*.json")):
        data = json.loads(file.read_text(encoding="utf-8"))
        records += data["records"]
        problems += data["problems"]
        if data["finished"]:
            finished.add(data["game"])
    problems += [f"game {n} did not finish" for n in range(1, len(GAMES) + 1) if n not in finished]
    return 0 if summary(records, problems, range(1, len(GAMES) + 1)) else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--spar", help="folder holding a copy of the Spar page's files")
    parser.add_argument("--standin", action="store_true")
    parser.add_argument("--game", type=int, choices=range(1, len(GAMES) + 1), help="play only this game (1-10)")
    parser.add_argument("--sum", help="add up the result files in this folder")
    parser.add_argument("--moves", type=int, default=MAX_OWN_MOVES, help="most moves of yours in one game")
    parser.add_argument("--think", type=float, default=6.0, help="seconds you look at the board before speaking")
    parser.add_argument("--check", type=float, default=5.0, help="seconds of the checking search")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", default="chess_selftest.json")
    args = parser.parse_args()
    if args.sum:
        return add_up(args.sum)
    path = chesscoach.engine_path()
    assert path, "Stockfish is not there: run .\\run.ps1 -Mode chess-setup"
    features.set_on("chess", True)
    page = RealSpar(args.spar) if args.spar else StandIn()
    picker = chess.engine.SimpleEngine.popen_uci(path)
    records, problems, finished = [], [], [False]
    numbers = [args.game] if args.game else list(range(1, len(GAMES) + 1))

    def save():  # after every move, so a stopped run still shows what was wrong
        Path(args.out).write_text(json.dumps({"game": args.game, "finished": finished[0], "page": page.name,
                                              "records": records, "problems": problems}), encoding="utf-8")
    try:
        for number in numbers:
            colour, kind = GAMES[number - 1]
            random.seed(args.seed * 100 + number)
            play(page, number, colour, kind, picker, random.Random(args.seed * 100 + number), args, records, problems, save)
        finished[0] = True
        save()
    finally:
        page.close()
        picker.quit()
        chesscoach.close()
        features.set_on("chess", False)
    print(f"page: {page.name}")
    ok = summary(records, problems, numbers)
    return 0 if ok or args.game else 1  # one game alone never decides: the levels are counted over all ten


if __name__ == "__main__":
    sys.exit(main())
