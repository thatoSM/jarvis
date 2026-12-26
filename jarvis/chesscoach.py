"""The chess board in front of you, and Stockfish's word on a move. The live model calls `chess_coach` with your move and
puts the facts it gets back in its own words; nothing here speaks.

Works on your Spar page, and on Lichess or Chess.com against their computer or on their analysis boards (chesspage.py
decides; a person or a BOT is always refused). The board is read as text; nothing here clicks, types or moves a piece.
While the coach is on and your game page is in front, Stockfish gets the answers ready before you ask."""
import os
import re
import shutil
import subprocess
import sys
import threading
import time

from . import chesspage, chesstalk, config, sight, uia, winfocus
from . import result as res
from .chesspage import NoBoard, Unclear

MOVETIME, DEEPTIME = 0.6, 5.0  # seconds: the best lines at once, then the deeper look while you are still thinking
CHECKTIME, PRETIME, QUICK = 0.5, 0.5, 0.15  # one move you named; one scored in advance; one when nothing was ready
DEEPCHECK = 0.9  # seconds: the second, deeper look before a better move is named
LIKELY = 16  # moves scored in advance besides the best lines
DEEPLINES = 2  # more lines split the search and made the labels worse in the self-test
WATCH_TITLES = re.compile(r"repertoire|drill|claude|lichess|chess\.com", re.I)  # other pages are never read in the background
TIE = 20  # centipawns: a smaller gap than this is a tie
STABLE_DEPTH, STABLE_RUN = 14, 4  # a best move is "settled" once this deep and unchanged this many depths
DEAR = 1.0  # pawns: a move that costs this much is never called good
SETTLE = 1.2  # seconds at most until the best move of a position stops changing
AHEAD = 150  # centipawns: still this far up after your move = still winning
REREADS = (0.0, 0.4)  # seconds to wait before each new read of a board your move does not fit
FACTS_FOR = 300.0  # seconds the last facts may still be talked about
PIECES = {"knight": 2, "bishop": 3, "rook": 4, "queen": 5, "king": 6, "pawn": 1}
NAMES = {value: name for name, value in PIECES.items()}
VALUE = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9, 6: 0}

_facts = {"at": float("-inf"), "text": "", "move": None}  # what the model was last told
_said = {"fen": ""}  # the position the last "Brilliant!" was looked at for
_engine = {"it": None}
_seen = {}  # fen -> (ply, where it was read): for the log line of each verdict
_cache = {}  # fen -> {"lines": [...], "deep": bool, "moves": {uci: (score, line, best)}}: only for that position
_lock = threading.RLock()  # one Stockfish, one question at a time
_asking = threading.Event()  # you are waiting for an answer: the background stands back
_watch = {"thread": None, "stop": None}
_reader = uia.PageReader()


# ---------- a move in notation or plain words -> legal moves ----------
_NOTATION = re.compile(r"([KQRBN]?)([a-h]?)([1-8]?)[x-]?([a-h][1-8])(?:=?([QRBN]))?[+#]?")
_WORD = "knight|bishop|rook|queen|king|pawn"
_PROMOTION = re.compile(rf"(?:=|\b(?:mak|promot|becom)\w*\b)[^.]*?\b({_WORD})\b")
_FROM = re.compile(rf"\b(?:{_WORD}) (?:on |from )?(?:the )?([a-h1-8])\b|\b(?:(?:the|my) ([a-h])|([b-h]))[ -](?:{_WORD})\b|\b([a-h]) takes\b")


def find_moves(said: str, board) -> list:
    """The legal moves these words fit: one = understood, several = ask which, none = not on this board. Everything named
    must fit. A bare square is a pawn move when a pawn can go there, else whatever piece can."""
    import chess
    text = " ".join((said or "").split()).strip(".!?")
    short = re.sub(r"[\s.]+", "", text)  # "n f 3"
    tries = (short, short[:1].upper() + short[1:].lower() if short[:1].lower() in "nrqk" else short.lower())  # a small b is the b pawn
    found = next(filter(None, map(_NOTATION.fullmatch, tries)), None)
    if found:
        letter, file, rank, to, new = found.groups()
        piece, start, takes = "PNBRQK".index(letter or "P") + 1 if letter else None, file + rank, "x" in short
        new = "PNBRQK".index(new) + 1 if new else chess.QUEEN
    else:
        text = chesstalk.normalise(text)
        if re.search(r"\bcastl|^[o0]-[o0]", text):
            long_side = bool(re.search(r"queen|long|[o0]-[o0]-[o0]", text))
            return [m for m in board.legal_moves if board.is_castling(m) and (chess.square_file(m.to_square) == 2) == long_side]
        text = re.sub(r"\b(?:queen|king) ?side\b", " ", text)  # "the queen side pawn" is not the queen
        making = _PROMOTION.search(text)
        new, text = PIECES[making[1]] if making else chess.QUEEN, _PROMOTION.sub(" ", text)
        text = re.sub(r"\b(?:takes?|captures?|taking)\b", "takes", text)
        squares, word, origin = re.findall(r"\b[a-h][1-8]\b", text), re.search(rf"\b(?:{_WORD})\b", text), _FROM.search(text)
        if not squares and not origin:
            return []
        piece, takes = PIECES[word[0]] if word else None, "takes" in text
        to = squares[-1] if squares else ""
        start = squares[-2] if len(squares) > 1 else next(filter(None, origin.groups()), "") if origin else ""
    moves = [m for m in board.legal_moves if m.promotion in (None, new) and chess.square_name(m.to_square).endswith(to)
             and (piece is None or board.piece_type_at(m.from_square) == piece) and (not takes or board.is_capture(m))
             and all(c in chess.square_name(m.from_square) for c in start)]
    pawns = [m for m in moves if board.piece_type_at(m.from_square) == chess.PAWN]
    return pawns if piece is None and pawns else moves


def recapture(board, move) -> bool:
    """You take on the square where they have just taken."""
    if not board.move_stack or not board.is_capture(move) or board.peek().to_square != move.to_square:
        return False
    before = board.copy()
    last = before.pop()
    return before.is_capture(last)


def speak(board, move) -> str:
    """"knight takes e5, check"."""
    import chess
    if board.is_castling(move):
        text = "castle " + ("queen side" if chess.square_file(move.to_square) == 2 else "king side")
    else:
        text = NAMES[board.piece_type_at(move.from_square)]
        verb = " takes back on " if recapture(board, move) else " takes " if board.is_capture(move) else " to "
        text += verb + chess.square_name(move.to_square)
        if move.promotion:
            text += " making a " + NAMES[move.promotion]
    after = board.copy()
    after.push(move)
    return text + (", mate" if after.is_checkmate() else ", check" if after.is_check() else "")


# ---------- the page -> a board ----------
def front():
    """(handle, title) of the window in front."""
    return winfocus.front(), sight.foreground_title()


def page(fresh=False):
    """(title, text) of the browser page in front. On Spar the title is the board, so the page's text is never read."""
    handle, title = front()
    if sys.platform == "win32" and not (winfocus.is_browser(title) and chesspage.chess_title(title)):
        # bring the game forward instead of giving up
        if winfocus.focus(lambda t: chesspage.chess_title(t) and winfocus.is_browser(t)):
            handle, title = front()
        elif not winfocus.is_browser(title):
            raise Unclear("your game page is not in front")
    if chesspage.kind(title) == "blocked" and chesspage.why_blocked(title, "") == chesspage.PERSON:
        return title, ""  # a person's game is not even read
    if chesspage.kind(title) == "other":
        return title, ""
    if fresh:
        _reader.close()  # a reader that has been running a while may be looking at an old copy of the page
        text = uia.page_text(handle)
    else:
        text = _reader.read(handle) or uia.page_text(handle)
    if front()[1] != title:
        raise Unclear("the page changed while I was reading it")
    if not text:
        raise Unclear("I could not read the browser page")
    return title, text


def read_page(fresh=False, quiet=False):
    """The position in front, after the check that help is allowed there. Runs again for every question and every move.
    Lichess and Chess.com are read from the page's text, so two reads must agree."""
    try:
        title, text = page(fresh=True) if fresh else page()
        found = chesspage.read(title, text)
        if chesspage.kind(title) != "other":
            again = chesspage.read(*page())
            if again.board.fen() != found.board.fen():
                raise NoBoard("two reads of the page disagree")
    except chesspage.Refused:
        _forget()
        raise
    except NoBoard as err:
        if not quiet or _seen.get("why") != err.why:  # the watcher looks twice a second: say it once
            print(f"[chess] no board: {err.why}"[:200])
        _seen["why"] = err.why
        raise
    _seen[found.board.fen()] = (found.ply, found.source)
    return found


# ---------- Stockfish ----------
def engine_path():
    if config.CHESS_ENGINE:
        return config.CHESS_ENGINE
    found = sorted((config.ROOT / "engines").rglob("stockfish*.exe" if sys.platform == "win32" else "stockfish*"))
    return str(found[-1]) if found else shutil.which("stockfish")


def engine():
    import chess.engine
    if _engine["it"] is None:
        path = engine_path()
        if not path:
            raise Unclear("Stockfish is not downloaded yet. Run .\\run.ps1 -Mode chess-setup")
        more = {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        it = chess.engine.SimpleEngine.popen_uci(path, **more)
        it.configure({"Threads": min(2, max(1, (os.cpu_count() or 2) // 2)), "Hash": 128})
        _engine["it"] = it
        import atexit
        atexit.register(close)
    return _engine["it"]


def close():
    with _lock:
        it, _engine["it"] = _engine["it"], None
        _cache.clear()
    if it is not None:
        try:
            it.quit()
        except Exception:
            pass


def _forget():
    """Help is not allowed here: end Stockfish and drop everything it worked out."""
    close()
    _facts.update(at=float("-inf"), text="", move=None)
    _said["fen"] = ""


def analyse(board, seconds=None, stop=None):
    """The two best lines, and whether the best move has settled: ([(move, score for the side to move, line), ...], bool)."""
    import chess.engine
    firsts = {}  # depth -> best move at that depth
    with engine().analysis(board, chess.engine.Limit(time=seconds or MOVETIME), multipv=2) as search:
        for info in search:
            if info.get("multipv", 1) == 1 and info.get("pv") and "depth" in info:
                firsts[info["depth"]] = info["pv"][0]
            if stop and stop(firsts):
                break
        infos = [i for i in search.multipv if i.get("pv") and "score" in i]
    return [(i["pv"][0], i["score"].pov(board.turn), i["pv"]) for i in infos], stable(firsts)


def stable(firsts) -> bool:
    """Deep enough, and the same best move for the last few depths."""
    depths = sorted(firsts)
    return bool(depths) and depths[-1] >= STABLE_DEPTH and len({firsts[d] for d in depths[-STABLE_RUN:]}) == 1


def analyse_move(board, move, best, seconds, background=False):
    """(your score, your line, the best move's score), both from one search so they can be compared. A search done in advance
    stops the moment you ask something, and gives None."""
    import chess.engine
    with engine().analysis(board, chess.engine.Limit(time=seconds), multipv=2, root_moves=[best, move]) as search:
        for _ in search:
            if background and _asking.is_set():
                return None  # WHY: you never wait for work done in advance
        infos = [i for i in search.multipv if i.get("pv") and "score" in i]
    found = {i["pv"][0]: (i["score"].pov(board.turn), i["pv"]) for i in infos}
    return found[move][0], found[move][1], found[best][0]


def lines_for(board):
    with _lock:
        fen = board.fen()
        if fen not in _cache:
            lines, settled_ = analyse(board)
            _cache[fen] = {"lines": lines, "moves": {}, "deep": False, "settled": settled_}
        return _cache[fen]["lines"]


def deepen(board):
    """A longer look at the best lines. It stops the moment you ask something."""
    import chess.engine
    with _lock:
        shallow = lines_for(board)
        with engine().analysis(board, chess.engine.Limit(time=DEEPTIME), multipv=DEEPLINES) as search:
            for _ in search:
                if _asking.is_set():
                    break
            infos = [i for i in search.multipv if i.get("pv") and "score" in i]
        entry = _cache[board.fen()]
        if len(infos) >= len(shallow) and not _asking.is_set():
            entry.update(lines=[(i["pv"][0], i["score"].pov(board.turn), i["pv"]) for i in infos], moves={}, deep=True, settled=True)


def settle(board, seconds=SETTLE):
    """Look until the best move stops changing (or the time is up)."""
    with _lock:
        lines_for(board)
        entry = _cache[board.fen()]
        if not entry["settled"]:
            lines, done = analyse(board, seconds, stable)
            if lines:
                entry.update(lines=lines, moves={}, settled=done or seconds >= SETTLE)


def score_for(board, move):
    """(score, line, the best move's score) for one move: from the best lines or worked out in advance, else checked now."""
    with _lock:
        cold = board.fen() not in _cache
        lines = lines_for(board)
        for first, score, line in lines:
            if first == move:
                return score, line, lines[0][1]
        entry = _cache[board.fen()]
        if move.uci() not in entry["moves"]:
            entry["moves"][move.uci()] = analyse_move(board, move, lines[0][0], QUICK if cold else CHECKTIME)
        return entry["moves"][move.uci()]


def checked(board, move) -> bool:
    """Has this move had the deeper look? The 5-second lines count, and so does one done for it."""
    entry = _cache.get(board.fen())
    if not entry:
        return False
    return move.uci() in entry.get("sure", ()) or (entry["deep"] and any(first == move for first, _, _ in entry["lines"]))


def check_deeper(board, move):
    """The best lines again, longer, then your move head to head with the best one."""
    with _lock:
        lines_for(board)
        entry = _cache.get(board.fen())
        if not entry or checked(board, move):
            return
        if not entry["deep"]:
            lines, _ = analyse(board, DEEPCHECK)
            if lines:
                entry.update(lines=lines, moves={}, settled=True, sure=set())
        if not any(first == move for first, _, _ in entry["lines"]):
            entry["moves"][move.uci()] = analyse_move(board, move, entry["lines"][0][0], DEEPCHECK * 0.6)
        entry.setdefault("sure", set()).add(move.uci())


def likely(board):
    """The moves a person is most likely to say, most likely first."""
    import chess

    def rank(move):
        piece = board.piece_type_at(move.from_square)
        return (4 * board.gives_check(move) + 4 * board.is_capture(move) + 6 * board.is_castling(move)
                + 3 * (piece in (chess.KNIGHT, chess.BISHOP)) + 2 * (chess.square_file(move.to_square) in (2, 3, 4, 5))
                + (piece == chess.PAWN))
    return sorted(board.legal_moves, key=rank, reverse=True)[:LIKELY]


# ---------- getting ready in the background ----------
def step() -> bool:
    """One small piece of work for the position in front. True = there is more to do now."""
    handle, title = front()
    if (sys.platform == "win32" and not winfocus.is_browser(title)) or not WATCH_TITLES.search(title or ""):
        if _engine["it"] is not None:
            close()  # you left the page
        return False
    try:
        found = read_page(quiet=True)
    except Unclear:
        return False
    if found.over or found.board.is_game_over():
        return False
    board = found.board
    if line := brilliant(board):
        from .tools import timers
        timers._notify(line)
    with _lock:
        for fen in [f for f in _cache if f not in _recent(board)]:
            del _cache[fen]  # an old position's results are thrown away
        if board.fen() not in _cache:
            lines_for(board)
            return True
        entry = _cache[board.fen()]
        if not entry["deep"]:
            deepen(board)
            return True
        lines = entry["lines"]
        known = {first.uci() for first, _, _ in lines} | set(entry["moves"])
        for move in likely(board):
            if move.uci() not in known:
                scored = analyse_move(board, move, lines[0][0], PRETIME, background=True)
                if scored is None:
                    return False
                entry["moves"][move.uci()] = scored
                return True
        for move in likely(board):
            if not checked(board, move):
                scored = analyse_move(board, move, lines[0][0], DEEPCHECK * 0.6, background=True)
                if scored is None:
                    return False
                entry["moves"][move.uci()] = scored
                entry.setdefault("sure", set()).add(move.uci())
                return True
    return False


def brilliant(board) -> str:
    """A line about the move you have just played (the computer has replied) when it was a brilliant one: said once, by himself.
    Only from what was worked out while you were thinking, so it costs nothing."""
    before = board.copy()
    if len(before.move_stack) < 2 or _said["fen"] == board.fen():
        return ""
    before.pop()
    move = before.pop()
    if not checked(before, move):
        return ""
    _said["fen"] = board.fen()
    with _lock:
        score, line, _ = score_for(before, move)
        good = label(before, move, _cache[before.fen()]["lines"], score, line) == "brilliant"
    if not good or _facts.get("move") == move and _facts["board"].fen() == before.fen():  # he has already told you
        return ""
    text = f"Brilliant! {speak(before, move).capitalize()}: you give up material and it works."
    _facts.update(at=time.monotonic(), text=text)
    return text


def _recent(board):
    """This position and the two before it: you may name the move you have just played."""
    earlier, fens = board.copy(), {board.fen()}
    for _ in range(2):
        if earlier.move_stack:
            earlier.pop()
            fens.add(earlier.fen())
    return fens


def _watching(stop):
    from . import features
    try:
        while not stop.is_set() and features.on("chess"):
            busy = False
            if not _asking.is_set() and engine_path():
                try:
                    busy = step()
                except Exception as err:  # a crashed engine is started afresh next time
                    print(f"[chess] {err}"[:160])
                    close()
                    stop.wait(5.0)
            stop.wait(0.05 if busy else 0.5)
    finally:
        _reader.close()
        close()


def start():
    """Watch for your game page (called while the coach is on)."""
    if sys.platform != "win32" or config.UNDER_TEST or (_watch["thread"] and _watch["thread"].is_alive() and not _watch["stop"].is_set()):
        return
    _watch["stop"] = threading.Event()
    _watch["thread"] = threading.Thread(target=_watching, args=(_watch["stop"],), daemon=True, name="chess-watch")
    _watch["thread"].start()


def shutdown():
    if _watch["stop"] is not None:
        _watch["stop"].set()
    close()


def missing() -> str:
    """What to say when the coach is turned on and cannot work yet, else ""."""
    return "" if engine_path() else "Stockfish is not downloaded yet. In PowerShell run .\\run.ps1 -Mode chess-setup"


# ---------- the verdict ----------
def chance(score) -> float:
    """Winning chance 0..100 from Stockfish's score (the curve lichess uses)."""
    if score.is_mate():
        return 100.0 if score.mate() > 0 else 0.0
    return 50 + 50 * (2 / (1 + 2.718281828 ** (-0.00368208 * score.score())) - 1)


def material(board, side):
    return sum(VALUE[p.piece_type] * (1 if p.color == side else -1) for p in board.piece_map().values())


def sacrifices(board, line) -> bool:
    """Do you end up at least two pawns of material down after the next exchanges of Stockfish's own line?
    The count is taken only when the captures are over: a line that stops in the middle of an exchange looks like a sacrifice."""
    after, before = board.copy(), material(board, board.turn)
    for index, move in enumerate(line):
        if index >= 4 and not after.is_capture(move):
            break
        after.push(move)
    value = settled(after)
    return (value if after.turn == board.turn else -value) <= before - 2


def settled(board, alpha=-99, beta=99, depth=10) -> int:
    """Material for the side to move once it has taken whatever is worth taking."""
    best = material(board, board.turn)
    if depth == 0 or best >= beta:
        return best
    alpha = max(alpha, best)
    for move in sorted(board.generate_legal_captures(), key=lambda m: -VALUE[board.piece_type_at(m.to_square) or 1]):
        board.push(move)
        value = -settled(board, -beta, -alpha, depth - 1)
        board.pop()
        best, alpha = max(best, value), max(alpha, value)
        if alpha >= beta:
            break
    return best


def tied(best_score, my_score) -> bool:
    if best_score.is_mate() or my_score.is_mate():
        return False
    return best_score.score() - my_score.score() < TIE


def label(board, move, lines, my_score, my_line) -> str:
    best_move, best_score, _ = lines[0]
    best, mine = chance(best_score), chance(my_score)
    second = chance(lines[1][1]) if len(lines) > 1 else 0.0
    loss = max(0.0, best - mine)
    top = move == best_move or loss < 1 or tied(best_score, my_score)  # a tie is a best move
    # WHY: far ahead, +35 and mate look the same as winning chances, but walking past a short mate is never "best"
    if move != best_move and best_score.is_mate() and 0 < best_score.mate() <= 3 and not my_score.is_mate():
        return "missed win"
    if recapture(board, move) and (top or loss < 5):
        return "best"  # taking back is obvious: never "great" or "brilliant"
    if top and len(lines) > 1 and loss <= 2 and mine >= 45 and second < 80 and sacrifices(board, my_line):
        return "brilliant"
    if move == best_move and len(lines) > 1 and best - second >= 10:
        return "great"
    if top:
        return "best"
    if best >= 90 and mine < 70:
        return "missed win"
    if loss >= 15:  # Lichess's limits: 5, 10 and 15 points of winning chance (lila Advice.scala)
        return "blunder"
    if loss >= 10:
        return "mistake"
    return "inaccuracy" if loss >= 5 else "good"


def idea(board, move) -> str:
    """What the move does, from the board alone."""
    import chess
    after = board.copy()
    after.push(move)
    if after.is_checkmate():
        return "it is mate"
    if after.is_check():
        return "it gives check"
    if recapture(board, move):
        return f"it takes back the {NAMES[board.piece_type_at(move.to_square)]}"
    if board.is_capture(move):
        taken = board.piece_type_at(move.to_square) or chess.PAWN
        return f"it wins a {NAMES[taken]}" if not after.is_attacked_by(after.turn, move.to_square) else f"it takes the {NAMES[taken]}"
    if board.is_castling(move):
        return "it gets your king safe"
    mover = VALUE[after.piece_type_at(move.to_square)]
    for square in after.attacks(move.to_square):
        piece = after.piece_at(square)
        if piece and piece.color == after.turn and piece.piece_type != chess.KING and (
                VALUE[piece.piece_type] > mover or not after.is_attacked_by(after.turn, square)):
            return f"it attacks the {NAMES[piece.piece_type]} on {chess.square_name(square)}"
    if board.fullmove_number <= 12 and board.piece_type_at(move.from_square) in (chess.KNIGHT, chess.BISHOP):
        return "it brings a piece into the game"
    return "Stockfish likes it best"


def drawback(board, move) -> str:
    """The main thing wrong with it: a piece left to be taken, else a bishop it shuts in. "" when there is none."""
    import chess
    after = board.copy()
    after.push(move)
    side = board.turn
    moved = after.piece_at(move.to_square)
    taken = VALUE[board.piece_type_at(move.to_square) or 1] if board.is_capture(move) else 0
    if moved.piece_type != chess.KING and exchange(after, move.to_square) > taken:
        return f"leaves the {NAMES[moved.piece_type]} on {chess.square_name(move.to_square)} to be taken"
    for square in after.pieces(chess.BISHOP, side):
        if chess.square_rank(square) == (0 if side == chess.WHITE else 7) and square != move.to_square \
                and len(board.attacks(square) & ~board.occupied_co[side]) > len(after.attacks(square) & ~after.occupied_co[side]):
            return f"shuts in the {chess.square_name(square)} bishop"
    return ""


def _find_move(said, board):
    """(board, moves) your words fit: this position, else the move you have just played (before or after the reply)."""
    moves = find_moves(said, board)
    earlier = board.copy()
    played = []
    while not moves and earlier.move_stack and len(played) < 2:
        played.append(earlier.pop())
        if played[-1] in find_moves(said, earlier):
            return earlier.copy(), [played[-1]]
    return board, moves


def _read_again(said):
    """The board read afresh until your move fits it, or the last try: (position, board, moves). The browser can hand out
    an old copy of the page for a moment."""
    for pause in REREADS:
        time.sleep(pause)
        found = read_page(fresh=True)
        board, moves = _find_move(said, found.board)
        if moves:
            break
    return found, board, moves


def _after(board, move):
    pos = board.copy()
    pos.push(move)
    return pos


def defenders(pos, square) -> list:
    """The pieces that could really take back there: a pinned one cannot, and a king cannot into a second attacker."""
    import chess
    colour = pos.color_at(square)
    found = [s for s in pos.attackers(colour, square) if not (pos.is_pinned(colour, s) and square not in pos.pin(colour, s))]
    if len(pos.attackers(not colour, square)) > 1:
        found = [s for s in found if pos.piece_type_at(s) != chess.KING]
    return sorted(found, key=lambda s: VALUE[pos.piece_type_at(s)] or 99)


def captures(pos, square) -> list:
    """Legal captures of that square, cheapest attacker first."""
    found = [m for m in pos.legal_moves if m.to_square == square and pos.is_capture(m)]
    return sorted(found, key=lambda m: VALUE[pos.piece_type_at(m.from_square)] or 99)


def exchange(pos, square) -> int:
    """Material the side to move wins by taking on that square and playing the swaps out. 0 = not worth taking."""
    import chess
    found = captures(pos, square)
    if not found:
        return 0
    taken = VALUE[pos.piece_type_at(square) or chess.PAWN]
    pos.push(found[0])
    won = max(0, taken - exchange(pos, square))
    pos.pop()
    return won


def passed(board):
    """The same position with the other side to move, or None while in check."""
    import chess
    if board.is_check():
        return None
    pos = board.copy()
    pos.push(chess.Move.null())
    return pos


def loose(board, move) -> list:
    """Your pieces that this move leaves to be won, the biggest first."""
    import chess
    pos, you, found = _after(board, move), board.turn, []
    taken = VALUE[board.piece_type_at(move.to_square) or chess.PAWN] if board.is_capture(move) else 0
    earlier = passed(board)
    for square in chess.SquareSet(pos.occupied_co[you] & ~pos.kings):
        won = exchange(pos, square) - (taken if square == move.to_square else 0)
        if won > 0 and not (square != move.to_square and earlier and exchange(earlier, square) > 0):
            found.append((won, square))
    return [square for _, square in sorted(found, reverse=True)]


# ---------- what the model is told ----------
def _square_list(squares) -> str:
    import chess
    return ", ".join(chess.square_name(s) for s in sorted(squares))


def _side(colour) -> str:
    return "White" if colour else "Black"


def _position(board) -> str:
    """The board in words, and who attacks and defends what: a model must never have to count that itself."""
    import chess
    sides = []
    for colour in (chess.WHITE, chess.BLACK):
        pieces = (f"{NAMES[p]} {_square_list(board.pieces(p, colour))}" for p in range(6, 0, -1) if board.pieces(p, colour))
        sides.append(f"{_side(colour)}: {'; '.join(pieces)}.")
    hit = [f"{_side(piece.color)} {NAMES[piece.piece_type]} {chess.square_name(s)} (attacked from {_square_list(board.attackers(not piece.color, s))}; "
           f"defended from {_square_list(defenders(board, s)) or 'nowhere'})" for s, piece in board.piece_map().items()
           if piece.piece_type != chess.KING and board.attackers(not piece.color, s)]
    return " ".join([*sides, f"Attacked: {'; '.join(hit) or 'nothing'}."])


def _line(board, moves) -> str:
    walk, said = board.copy(), []
    for move in moves[:5]:
        said.append(speak(walk, move))
        walk.push(move)
    return ", then ".join(said) or "none"


def judge(board, move):
    """Stockfish's facts about one move, after the deeper look."""
    check_deeper(board, move)
    my_score, my_line, best_score = score_for(board, move)
    lines = lines_for(board)
    best, _, best_line = lines[0]
    lines = [(best, best_score, best_line), *lines[1:]]
    what = found = label(board, move, lines, my_score, my_line)
    same = move == best or tied(best_score, my_score)
    mates = my_score.is_mate() or best_score.is_mate()
    cost = 0.0 if same or mates else (best_score.score() - my_score.score()) / 100
    if what == "good" and cost >= DEAR:  # WHY: far ahead or far behind, a big loss hardly moves the winning chances
        ahead = my_score.mate() > 0 if my_score.is_mate() else my_score.score() >= AHEAD
        what = "still winning, but not the best" if ahead else "inaccuracy"
    ply, source = _seen.get(board.fen(), (board.ply(), "history"))
    print(f"[chess] verdict: fen={board.fen()} | ply={ply} | source={source} | move={board.san(move)} | {what}")
    _facts.update(board=board, move=move, label=found, scores=(best_score, my_score))
    after = _after(board, move)
    left = [] if same else loose(board, move)
    facts = [f"Stockfish on {speak(board, move)} by {_side(board.turn)}: {what}.",
             f"What it does: {idea(board, move).removeprefix('it ')}." if idea(board, move) != "Stockfish likes it best" else "",
             f"It {drawback(board, move)}." if drawback(board, move) else "",
             f"It leaves to be won: {', '.join(NAMES[after.piece_type_at(s)] + ' ' + _square_list([s]) for s in left)}." if left else "",
             "It allows a forced mate." if my_score.is_mate() and my_score.mate() < 0 else "",
             "It misses a forced mate." if best_score.is_mate() and best_score.mate() > 0 and not my_score.is_mate() else ""]
    if same:
        facts.append("No move is better.")
    else:
        why = idea(board, best).removeprefix("it ")
        facts += [f"Better is {speak(board, best)}{f' ({why})' if why != 'Stockfish likes it best' else ''}{f', worth {cost:.1f} pawns more' if cost else ''}.",
                  f"Line after the better move: {_line(_after(board, best), best_line[1:])}."]
    if not after.is_game_over():
        facts.append(f"Line after this move: {_line(after, my_line[1:])}.")
    return " ".join(x for x in facts if x) + f"\nBoard after it. {_position(after)}"


def _best_now(board):
    """Stockfish's facts about the position itself."""
    settle(board)
    lines = lines_for(board)
    best, score, line = lines[0]
    how = (f"mate in {abs(score.mate())} for {_side(board.turn if score.mate() > 0 else not board.turn)}" if score.is_mate()
           else f"{score.score() / 100:+.1f} pawns for {_side(board.turn)}")
    second = f" Next best is {speak(board, lines[1][0])}." if len(lines) > 1 else ""
    return (f"{_side(board.turn)} to move, {how}. Stockfish's best move is {speak(board, best)}.{second} "
            f"Main line: {_line(board, line)}.\nBoard. {_position(board)}")


def _answer(said: str):
    found = read_page()
    board, moves = _find_move(said, found.board) if said else (found.board, [])
    if said and not moves:
        found, board, moves = _read_again(said)
    if found.over and board.fen() == found.board.fen():
        return res.asked("That game is over, so there is no move to judge.")
    if len(moves) == 1:
        return res.ok(judge(board, moves[0]), "Stockfish", say="I checked it, but could not put it into words. Please ask me again.")
    if not said:
        return res.ok(_best_now(board), "Stockfish", say="I looked at the board, but could not put it into words. Please ask me again.")
    if moves:
        options = " or ".join(f"{speak(board, m)} from {_square_list([m.from_square])}" for m in moves[:4])
        return res.asked(f"NOT JUDGED: {said!r} fits more than one move: {options}. Ask the user which one.", say=f"Which one: {options}?")
    legal = ", ".join(board.san(m) for m in board.legal_moves)
    return res.asked(f"NOT JUDGED: no legal move fits {said!r}. {_side(board.turn)} can play: {legal}. You may have misheard, or the page is "
                     "behind. Do not judge anything; ask the user which move they mean.", say="I can't find that move on the board. Which move do you mean?")


def answer(said: str = ""):
    """The facts for the model, or why there are none. Every failure is said as it is."""
    _asking.set()
    try:
        reply = _answer((said or "").strip())
    except chesspage.Refused as err:
        return res.refused(str(err), "sensitive", str(err))
    except Unclear as err:
        text = str(err).rstrip(".")
        return res.failed(f"NOT JUDGED: {text}.", getattr(err, "why", "") or text, "the page in front", say=f"I can't judge that: {text}.")
    except Exception as err:  # the engine crashed or was not a chess engine
        close()
        return res.failed("NOT JUDGED: Stockfish or the board failed.", str(err)[:100], "Stockfish",
                          say="Stockfish or the board failed, so I can't judge that.")
    finally:
        _asking.clear()
    if reply.status == res.OK:
        _facts.update(at=time.monotonic(), text=str(reply))
    return reply


def unchecked(text: str, req=None) -> bool:
    """Is this a sentence of a model that judges or names a chess move although Stockfish did not?"""
    if not chesstalk.model_claims(text) or any(name == "chess_coach" and result.status == res.OK for name, result in getattr(req, "results", ())):
        return False
    return not backed(text) and (chesstalk.names_a_move(text) or on_a_board())


def on_a_board() -> bool:
    """A chess page is in front, or the talk was about chess just now: only then is "good move" about a chess move."""
    return chesspage.chess_title(sight.foreground_title()) or time.monotonic() - _facts["at"] <= FACTS_FOR


def backed(text: str) -> bool:
    """Did Stockfish just say something about every square in `text`? For talk that follows a verdict."""
    squares = set(re.findall(r"\b[a-h][1-8]\b", (text or "").lower()))
    return bool(squares) and time.monotonic() - _facts["at"] <= FACTS_FOR and squares <= set(re.findall(r"\b[a-h][1-8]\b", _facts["text"]))
