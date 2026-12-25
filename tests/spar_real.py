"""The real Spar page (thatoSM/chess-coach, cloned beside this repository), checked against what Jarvis reads from its title.

  python tests/spar_real.py games --spar DIR             200 random games; at every ply Jarvis's board must equal the real one
  python tests/spar_real.py windows --spar DIR --channel chrome|msedge [--timing]
                                                         whole games on Windows: the title is read from the real window

--timing also speaks each verdict with the Piper voice and fails when the typical (median) reply is too slow."""
import argparse
import random
import statistics
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import chess  # noqa: E402

from chess_selftest import serve  # noqa: E402
from jarvis import chesscoach, chesspage, features, sight, winfocus  # noqa: E402

FIRST_SOUND, FULL_REPLY = 1.0, 5.0  # seconds, typical (median). The better move and a reason are never cut to save time
CASTLES = "r3k2r/pppq1ppp/2npbn2/2b1p3/2B1P3/2NPBN2/PPPQ1PPP/R3K2R w KQkq - 6 8"
PROMOTES = "7k/P7/8/8/8/8/6K1/8 w - - 0 60"


class Page:
    def __init__(self, folder, channel=None):
        from playwright.sync_api import sync_playwright
        self.server, url = serve(folder)
        self.play = sync_playwright().start()
        how = {"channel": channel, "headless": False, "args": ["--start-maximized"]} if channel else {}
        local = Path("/opt/pw-browsers/chromium")
        if not channel and local.exists():
            how["executable_path"] = str(local)
        self.browser = self.play.chromium.launch(**how)
        self.page = self.browser.new_page(**({"no_viewport": True} if channel else {}))
        self.page.route("https://**", lambda route: route.abort())
        self.page.goto(url + "/index.html")
        self.page.wait_for_function("typeof spNew === 'function' && typeof spTitle === 'function' && typeof WINIT !== 'undefined'", timeout=90000)
        self.page.get_by_text("Spar", exact=True).first.click()

    def new_game(self, colour="w", start=None, book=False):
        self.page.evaluate("""([colour, start, book]) => {
            sp.token++; sfStop(); clearInterval(spTimer); sp.state = 'idle';
            Object.assign(spPref, {elo: 1320, adapt: false, clk: 'off', pcol: colour, src: book ? 'lines' : 'start'});
            if (start) { sp.col = colour; sp.startFen = start; sp.v = null; sp.line = null; sp.lineId = null; sp.wi = null; spNew(true); return; }
            if (book) { spKind = 'win'; const id = spRepIds().concat(LINES.map(l => l.id)).find(i => colOf(i) === colour);
                selected.clear(); selected.add(id); sp.next = {lineId: id, v: null}; }
            sp.lastCol = colour === 'w' ? 'b' : 'w';
            spNew(false);
        }""", [colour, start, book])

    def real(self):
        """The board the page really holds."""
        state = self.page.evaluate("({start: sp.startFen, ucis: sp.ucis, over: sp.state === 'over'})")
        board = chess.Board(state["start"]) if state["start"] else chess.Board()
        for uci in state["ucis"]:
            board.push_uci(uci)
        return board, state["over"]

    def wait_turn(self):
        self.page.wait_for_function("sp.state === 'over' || (sp.state === 'play' && sp.game.turn() === sp.col)", timeout=90000)

    def move(self, move):
        self.page.evaluate("([f, t]) => spUser(f, t)", [chess.square_name(move.from_square), chess.square_name(move.to_square)])

    def close(self):
        self.browser.close()
        self.play.stop()
        self.server.shutdown()


def games(args) -> int:
    """Random moves for both sides straight into the page (no engine), so 200 games take minutes."""
    page = Page(args.spar)
    rng, mismatches, plies = random.Random(2512), [], 0
    try:
        page.page.evaluate("window.spNext = () => {}")
        for game in range(args.games):
            start = (None, None, None, CASTLES, PROMOTES)[game % 5]
            page.new_game("w" if game % 2 else "b", start)
            oracle = chess.Board(start) if start else chess.Board()
            for ply in range(rng.randint(20, 160) + 1):
                title = page.page.title()
                try:
                    found = chesspage.read(title, "")
                    if found.board.fen() != oracle.fen() or found.ply != ply:
                        mismatches.append((game, ply, oracle.fen(), title))
                except chesspage.Unclear as err:
                    mismatches.append((game, ply, getattr(err, "why", err), title))
                plies += 1
                if oracle.is_game_over():
                    break
                move = rng.choice(list(oracle.legal_moves))
                promotion = chess.piece_symbol(move.promotion) if move.promotion else None
                ok = page.page.evaluate("([f, t, p]) => !!spPlay({from: f, to: t, promotion: p || undefined})",
                                        [chess.square_name(move.from_square), chess.square_name(move.to_square), promotion])
                assert ok, f"the page refused {move} in {oracle.fen()}"
                oracle.push(move)
    finally:
        page.close()
    for bad in mismatches[:10]:
        print("MISMATCH", bad)
    print(f"{args.games} random games, {plies} positions, {len(mismatches)} mismatches")
    return 1 if mismatches else 0


def read_jarvis(page):
    """Jarvis's board for the window in front, and how long after the page it arrived. Fails after 2 s."""
    real, _ = page.real()
    began = time.monotonic()
    while True:
        try:
            found = chesscoach.read_page()
            if found.board.fen() == real.fen():
                return found, time.monotonic() - began
            problem = f"Jarvis has {found.board.fen()}, the page has {real.fen()}"
        except chesspage.Unclear as err:
            problem = f"{err} {getattr(err, 'why', '')}"
        assert time.monotonic() - began < 2.0, f"{problem}; window: {ascii(sight.foreground_title())}"
        time.sleep(0.02)


def words(board, move) -> str:
    if board.is_castling(move):
        return f"my move is castle {'king' if chess.square_file(move.to_square) == 6 else 'queen'} side"
    piece = chess.piece_name(board.piece_type_at(move.from_square))
    said = f"my move is {piece} {chess.square_name(move.from_square)} {'takes' if board.is_capture(move) else 'to'} {chess.square_name(move.to_square)}"
    return said + f" and make a {chess.piece_name(move.promotion)}" if move.promotion else said


def pick(board, rng):
    """Castle or promote when possible, else a move that gets on with the game."""
    moves = [m for m in board.legal_moves if m.promotion in (None, chess.QUEEN)]
    for wanted in (lambda m: m.promotion, board.is_castling, board.is_capture):
        if chosen := [m for m in moves if wanted(m)]:
            return rng.choice(chosen)
    return rng.choice(moves)


class Timing:
    def __init__(self):
        from jarvis import voices
        self.voice = voices.load_piper()
        list(self.voice.synthesize("Ready."))  # the first run loads the model, as at Jarvis's start
        self.first, self.full, self.said = [], [], []

    def add(self, thought, text):
        from jarvis.tts import split_sentences
        sentences = split_sentences(text)
        sentences = sentences if isinstance(sentences, list) else [text]
        first, length = None, 0.0
        for sentence in sentences:
            began = time.monotonic()
            chunks = list(self.voice.synthesize(sentence))
            first = thought + time.monotonic() - began if first is None else first
            length += sum(len(c.audio_int16_array) / c.sample_rate for c in chunks)
        self.first.append(first)
        self.full.append(first + length)
        self.said.append((round(first + length, 2), text))

    def report(self) -> bool:
        first, full = statistics.median(self.first), statistics.median(self.full)
        print(f"first sound: median {first:.2f} s, worst {max(self.first):.2f} s (limit {FIRST_SOUND:.0f} s)")
        print(f"full reply spoken: median {full:.2f} s, worst {max(self.full):.2f} s (limit {FULL_REPLY:.0f} s)")
        for took, text in sorted(self.said, reverse=True)[:6]:
            print(f"  long: {took:.2f} s {text!r}")
        return first <= FIRST_SOUND and full <= FULL_REPLY


def play(page, rng, timing, label, limit, seen):
    """Play on from the page's position, asking Jarvis for a verdict on every move before making it."""
    for turn in range(limit):
        page.wait_turn()
        real, over = page.real()
        if over or real.is_game_over():
            return
        found, late = read_jarvis(page)
        seen["positions"] += 1
        seen["late"] = max(seen["late"], late)
        expected = page.page.evaluate("sp.inBook ? sp.bookLine[sp.sans.length] || null : null")  # your opening's next move
        seen["book"] |= bool(expected)
        seen["book_ended"] |= seen["book"] and not expected
        move = found.board.parse_san(expected) if expected else pick(found.board, rng)
        end = time.monotonic() + 2.0  # you think for a moment; the coach gets ready, as it does at home
        while time.monotonic() < end and chesscoach.step():
            pass
        said = words(found.board, move)
        began = time.monotonic()
        reply = chesscoach.try_local(said, said)
        took = time.monotonic() - began
        assert reply is not None and reply.status == "ok" and chesscoach._last["mine"][0] == move, f"{label}: {said!r} -> {reply}"
        assert chesscoach._last["board"].fen() == real.fen(), f"{label}: judged on a board that is not the real one"
        if timing:
            timing.add(took, reply.say)
        seen["castled"] |= found.board.is_castling(move)
        seen["promoted"] |= bool(move.promotion)
        page.move(move)


def windows(args) -> int:
    from jarvis import chess_setup
    from jarvis.tools import tabs  # noqa: F401
    from windows_chess_smoke import get
    if not chesscoach.engine_path():
        assert chess_setup.main(ask=lambda q="": "yes", get=get) == 0
    features.set_on("chess", True)
    timing = Timing() if args.timing else None
    page, rng = Page(args.spar, args.channel), random.Random(2512)
    seen = {"positions": 0, "late": 0.0, "castled": False, "promoted": False, "book": False, "book_ended": False}
    try:
        end = time.monotonic() + 60
        while not winfocus.focus(lambda t: "drill" in t.lower(), wait=1.0):
            assert time.monotonic() < end, "the page did not come to the front"
        for label, start, book, limit in (("book game", None, True, 40), ("castling", CASTLES, False, 10), ("promotion", PROMOTES, False, 6),
                                          ("a whole game", None, False, 60)):
            page.new_game("w", start, book)
            play(page, rng, timing, label, limit, seen)
            print(f"{label}: ok, {seen['positions']} positions so far", flush=True)
        # takeback: Spar's own "Replay from this position" goes back to an earlier move
        page.new_game("w")
        play(page, rng, None, "before the takeback", 4, seen)
        page.wait_turn()
        page.page.evaluate("""() => { spEnd('loss', 'You resigned.'); sp.rev = {col: sp.col, sans: sp.sans.slice()}; sp.revFens = sp.fens.slice(); sp.ply = 4;
            document.getElementById('spFromHere').click(); }""")
        assert page.real()[0].fen() != chess.STARTING_FEN
        play(page, rng, timing, "after the takeback", 4, seen)
        print("takeback: ok")
        # leaving Spar: no board, so nothing is judged
        page.page.evaluate("setMode('open')")
        time.sleep(1)
        said = "my move is pawn e2 to e4"
        reply = chesscoach.try_local(said, said)
        assert reply.say == chesspage.NO_BOARD, str(reply)
        print("outside Spar:", reply.say)
    finally:
        chesscoach._reader.close()
        chesscoach.close()
        features.set_on("chess", False)
        page.close()
    print(f"{args.channel}: {seen['positions']} positions read from the window title, 0 wrong; the title was at most {seen['late']:.2f} s behind")
    missing = [name for name in ("castled", "promoted", "book_ended") if not seen[name]]
    fast = timing is None or timing.report()
    assert not missing, f"never happened: {missing}"
    return 0 if fast else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("games", "windows"))
    parser.add_argument("--spar", required=True, type=Path)
    parser.add_argument("--channel", default="chrome")
    parser.add_argument("--games", type=int, default=200)
    parser.add_argument("--timing", action="store_true")
    args = parser.parse_args()
    sys.exit(games(args) if args.mode == "games" else windows(args))
