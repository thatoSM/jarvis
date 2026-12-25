"""Live chess coach: on your Spar page, and on Lichess or Chess.com against their computer or on their analysis boards
(chesspage.py decides; a person or a BOT is always refused). You say your move and why; Stockfish on this PC judges it.

It reads the move list as text from the browser, rebuilds the board with python-chess and never clicks, types or moves a
piece. While the coach is on and your game page is in front, Stockfish gets the answers ready before you ask. Nothing it
finds is shown or said until you have said your move or asked for a hint."""
import functools
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time

from . import ack, chesspage, chesstalk, config, names, sight, uia, winfocus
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
SETTLE = 1.2  # seconds more, when you ask about a verdict whose best move was not settled yet
DEAR = 1.0  # pawns: a move that costs this much is never called good
AHEAD = 150  # centipawns: still this far up after your move = still winning
CHECKING = 0.9  # seconds: past this a "why" says "Checking."
REREADS = (0.0, 0.4)  # seconds to wait before each new read of a board your move does not fit
NOT_LATEST = "I can't see the latest board."
WHY_WINDOW = 300.0  # "why?" means the chess move only this long after a verdict
PIECES = {"knight": 2, "bishop": 3, "rook": 4, "queen": 5, "king": 6, "pawn": 1}
NAMES = {value: name for name, value in PIECES.items()}
VALUE = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9, 6: 0}
MY_MOVE = re.compile(r"\b(?:my move is|i(?:'m| am)? going to (?:play|push|move)|i(?:'m| am) thinking(?: of| about)?|i (?:want|would like|plan) to play|"
                     r"i'?d play|i would play|i will play|i'?ll play|i played|coach my move)\b(.*)", re.I | re.S)
REASON = re.compile(r"\b(?:because|since|so that|as it|as he|which|cause)\b", re.I)

_last = {"at": 0.0, "board": None, "best": None, "mine": None, "info": None, "scores": None, "text": "", "about": "", "named": None, "seq": 0}
notify = None  # main.py sets it: speaks a line that is not the answer to a sentence ("Checking.")
_hints = {"fen": None, "step": 0}
_engine = {"it": None}
_seen = {}  # fen -> (ply, where it was read): for the log line of each verdict
_cache = {}  # fen -> {"lines": [...], "deep": bool, "moves": {uci: (score, line, best)}}: only for that position
_lock = threading.RLock()  # one Stockfish, one question at a time
_asking = threading.Event()  # you are waiting for an answer: the background stands back
_checking = threading.Event()  # a verdict is being checked deeper: the background stands back for that too
_watch = {"thread": None, "stop": None}
_reader = uia.PageReader()


# ---------- your words -> one legal move ----------
# "n b3" and "en b3" are how the hearing writes "knight b3"; "nb3", "n to b3", "n takes d4" and "n b d2" too
_LONE_N = re.compile(r"\b(?:(?:n|en)\b(?=[\s-]*(?:(?:to|on|takes|x)[\s-]*)?(?:[a-h][\s-]+)?[a-h][1-8]\b)|n(?=x?[a-h]?x?[a-h][1-8]\b))")


_PROMOTION = re.compile(r"\b(?:and\s+)?(?:mak(?:e|es|ing)|promot(?:e|es|ed|ing|ion))\b(?:\s+(?:it|that|the pawn|to|into|a|an|new))*"
                        r"\s+(knight|bishop|rook|queen)\b")


def _knight_word(text: str) -> str:
    return _LONE_N.sub("knight ", text)


def said_knight(said: str) -> bool:
    text = _knight_word(_PROMOTION.sub(" ", REASON.split(chesstalk.normalise(said))[0]))
    return bool(re.search(r"\bknight\b", re.sub(r"\b(?:takes?|captures?) (?:(?:the|their|his) )?knight\b", "takes", text)))  # the one taken is not yours


_PIECE_WORDS = "knight|bishop|rook|queen|king|pawn"


def named_from(text: str) -> str:
    """Where you said the piece stands: "f1", "f" or "1". "" when you did not say. `text` is already normalised."""
    squares = re.findall(r"[a-h][1-8]", text)
    if len(squares) > 1:
        return squares[-2]
    for pattern in (rf"\b(?:{_PIECE_WORDS}) (?:on |from )?(?:the )?([a-h1-8])\b(?! (?:{_PIECE_WORDS}))",  # "rook a d1", "rook f to d1"
                    rf"\b(?:the|my) ([a-h]) (?:{_PIECE_WORDS})\b", rf"\b([b-h]) (?:{_PIECE_WORDS})\b",  # "the f rook"; "a rook" is just a rook
                    r"\bfrom (?:the )?([a-h1-8])\b", r"\b([a-h]) (?:takes|captures)\b"):
        if found := re.search(pattern, text):
            return found[1]
    return ""


def _stands(move, where: str) -> bool:
    import chess
    name = chess.square_name(move.from_square)
    return name[1] == where if where.isdigit() else name.startswith(where)


# "d3 to protect e4", "bishop c4 attacking f7": the square after these is why, not where. Only cut after a square
_PURPOSE = re.compile(r"(?<=[a-h][1-8])\W.*?\b(?:to (?:protect|defend|attack|support|guard|cover|control|stop|threaten|hit|target|pressure|block)|"
                      r"(?:protect|defend|attack|support|guard|cover|control|threaten|hitt|target)(?:ing|s))\b.*", re.S)


def _words(said: str) -> str:
    text = _PURPOSE.sub("", REASON.split(chesstalk.normalise(said))[0])
    text = _PROMOTION.sub(" ", text)
    text = re.sub(r"\b(?:captures?|take)\b", "takes", text).replace("takes back", "takes")
    return _knight_word(re.sub(r"[,.!?]", " ", text))


def parse_move(said: str, board):
    """(legal moves that fit your words). One = understood; several = which one; none = not on this board.
    Every square and file you name must fit: nothing you said is ever dropped to make a move fit."""
    import chess
    # "a8 and promote to a queen": a pawn move. The piece named after promote or make is never the one that moves
    promoted = _PROMOTION.search(REASON.split(chesstalk.normalise(said))[0])
    text = _words(said)
    if re.search(r"\bcastl|\bo ?-? ?o\b", text):
        long_side = bool(re.search(r"queen|long|o-o-o", text))
        return [m for m in board.legal_moves if board.is_castling(m) and (chess.square_file(m.to_square) == 2) == long_side]
    squares = re.findall(r"[a-h][1-8]", text)
    piece = next((PIECES[w] for w in re.findall(_PIECE_WORDS, text)), None)
    where = named_from(text)
    if piece is None and len(squares) < 2 and not where and "takes" not in text:
        for token in re.findall(r"\b(?:[nbrqk]?[a-h]?[1-8]?x?[a-h][1-8](?:=?[qrbn])?)\b", text):  # "nf3", "exd5"
            for san in (token, token[0].upper() + token[1:]):
                try:
                    return [board.parse_san(san)]
                except ValueError:
                    pass
            if len(token) > 2:
                return []  # "rfd1" and no rook on f can go there: never the pawn to d1
    if not squares:
        file = re.search(r"\b([a-h]) pawn\b", text)  # "push the d pawn"
        if not file:
            return []
        return [m for m in board.legal_moves if board.piece_type_at(m.from_square) == chess.PAWN
                and chess.square_name(m.from_square)[0] == file[1] and m.promotion in (None, chess.QUEEN)]
    to, takes = chess.parse_square(squares[-1]), "takes" in text
    if piece is None and not takes and not where:
        piece = 1
    moves = [m for m in board.legal_moves if m.to_square == to and (piece is None or board.piece_type_at(m.from_square) == piece)]
    if takes:
        moves = [m for m in moves if board.is_capture(m)]
        if piece is None and len(where) == 1:  # "c takes d3" is the c pawn, never the bishop on c4
            moves = [m for m in moves if board.piece_type_at(m.from_square) == chess.PAWN]
    if where:
        moves = [m for m in moves if _stands(m, where)]
    promotion = PIECES[promoted[1]] if promoted else chess.QUEEN
    return [m for m in moves if m.promotion in (None, promotion)]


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
    _last.update(at=0.0, board=None, best=None, mine=None, info=None, about="", named=None)
    _hints.update(fen=None, step=0)


def _busy() -> bool:
    return _asking.is_set() or _checking.is_set()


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
            if background and _busy():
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
                if _busy():
                    break
            infos = [i for i in search.multipv if i.get("pv") and "score" in i]
        entry = _cache[board.fen()]
        if len(infos) >= len(shallow) and not _busy():
            entry.update(lines=[(i["pv"][0], i["score"].pov(board.turn), i["pv"]) for i in infos], moves={}, deep=True, settled=True)


def is_settled(board) -> bool:
    return _cache.get(board.fen(), {}).get("settled", True)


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
        return (4 * board.gives_check(move) + 4 * board.is_capture(move) + 3 * board.is_castling(move)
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
    with _lock:
        for fen in [f for f in _cache if f not in _recent(board)]:
            del _cache[fen]  # an old position's results are thrown away
        if board.fen() not in _cache:
            lines_for(board)
            return True
        judged = _last["board"]
        if judged is not None and judged.fen() in _cache and not _cache[judged.fen()]["deep"]:
            deepen(judged)  # so "why?" names a settled best move; nothing is said until you ask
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


def _said(word, text, more=()):
    """A result whose words are exactly what you hear, in this PC's own voice: Gemini never rewords a chess answer."""
    reply = word(text, *more, say=text)
    reply.own_voice = True
    return reply


def with_idea(board, move, start: str) -> str:
    """"Best is knight takes e5: it wins a pawn." A check or mate is already in the move's name, so it is not said again."""
    why = idea(board, move)
    return f"{start}." if why in ("it is mate", "it gives check") else f"{start}: {why}."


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


def missed(board, move, best, my_score, my_line, best_score) -> str:
    import chess
    after = board.copy()
    after.push(move)
    if len(my_line) > 1:
        reply = my_line[1]
        if my_score.is_mate() and my_score.mate() < 0:
            return f"It allows mate, starting with {speak(after, reply)}."
        if after.is_capture(reply):
            taken = after.piece_type_at(reply.to_square) or chess.PAWN
            if VALUE[taken] >= 3 and sacrifices(board, my_line):
                return f"It lets them play {speak(after, reply)}, and you lose material."
    if board.gives_check(best) or board.is_capture(best):
        return f"You missed a {'check' if board.gives_check(best) else 'capture'}."
    if best_score.is_mate() or my_score.is_mate():
        return "You missed a forced mate."
    return f"It costs about {abs(best_score.score() - my_score.score()) / 100:.1f} pawns."


# ---------- what you can say ----------
def _stats():
    try:
        return json.loads((config.DATA_DIR / "chess_stats.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"positions": 0, "found": 0, "last": ""}


def _count(fen, found):
    stats = _stats()
    if stats.get("last") == fen:  # the same position is counted once
        return
    stats = {"positions": stats["positions"] + 1, "found": stats["found"] + int(found), "last": fen}
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    (config.DATA_DIR / "chess_stats.json").write_text(json.dumps(stats), encoding="utf-8")


def _find_move(said, board):
    """(board, moves) your words fit: this position, else the move you have just played (before or after the reply)."""
    moves = parse_move(said, board)
    earlier = board.copy()
    played = []
    while not moves and earlier.move_stack and len(played) < 2:
        played.append(earlier.pop())
        if played[-1] in parse_move(said, earlier):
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


def verdict(said: str):
    _moved_on()
    found = read_page()
    board, moves = _find_move(said, found.board)
    if not moves and chesstalk.names_a_move(said):
        found, board, moves = _read_again(said)
    if found.over and board.fen() == found.board.fen():
        return _said(res.asked, "That game is over, so there is no move to judge.")
    if not moves:
        if not chesstalk.names_a_move(said):
            return _said(res.asked, "I did not catch a move. Say the piece and the square.")
        # WHY never "illegal": you play on the real board, so a move that does not fit means this copy of it is behind
        return _said(res.asked, NOT_LATEST)
    if len(moves) > 1:
        import chess
        froms = sorted({chess.square_name(m.from_square) for m in moves})
        if len(froms) > 1:
            return _said(res.asked, f"Which one, from {' or '.join(froms)}?")
        return _said(res.asked, f"Which one, to {' or '.join(sorted(chess.square_name(m.to_square) for m in moves))}?")
    return judge(board, moves[0], said)


def judge(board, move, said=""):
    """The verdict at once. When your move has not had the deeper look yet, the better move follows by itself (with no
    way to speak a second line, the look is done first)."""
    seq = _moved_on()
    with _lock:
        lines_for(board)
    if notify is None and not checked(board, move):
        _look_deeper(board, move)
    text, about, what, named, lines, my_line, scores = _verdict_text(board, move, said)
    ply, source = _seen.get(board.fen(), (None, None))
    if ply is None:  # the position before the last move or two
        ply, source = next(((p - 1, s) for p, s in (_seen.get(_after(board, m), (None, None)) for m in board.legal_moves) if p), (board.ply(), "history"))
    print(f"[chess] verdict: fen={board.fen()} | ply={ply} | source={source} | move={board.san(move)} | said={text!r}")
    _last.update(at=time.monotonic(), board=board, best=lines[0][2], mine=my_line, info=what, scores=scores, text=text,
                 about=about, named=named)
    reply = _said(res.ok, text, ("Stockfish",))
    if named is None and notify is not None and not checked(board, move):
        threading.Thread(target=_follow_up, args=(board, move, seq, text), daemon=True, name="chess-check").start()
        return reply
    return _captioned(reply, board, move, lines, my_line, what)


def _look_deeper(board, move):
    _checking.set()
    try:
        check_deeper(board, move)
    finally:
        _checking.clear()


def _captioned(reply, board, move, lines, my_line, what):
    """The fuller explanation goes on the captions, unspoken."""
    from . import chesswhy
    reply.caption = ""
    best = lines[0][0]
    same = move == best or tied(lines[0][1], _last["scores"][0])
    try:
        _last["best"] = lines[0][2]
        if not same:
            more = chesswhy.why_verdict(board, my_line, lines[0][2], same, what)
        elif len(my_line) > 1:  # a good move: no warnings about a gambit pawn, just what to expect
            after = board.copy()
            after.push(move)
            more = f"Expect {_say_move(after, my_line[1]).split(',')[0]} in reply."
        else:
            more = ""
    except Exception as err:  # the captions are extra: the verdict never waits on them
        print(f"[chess] no fuller explanation: {err}"[:160])
        return reply
    reply.caption = " ".join(dict.fromkeys(x for x in (str(reply), more) if x))
    return reply


def _follow_up(board, move, seq, first: str):
    """The better move, a moment after the verdict. Dropped when you have moved on."""
    try:
        _look_deeper(board, move)
        if _last["seq"] != seq:
            return
        text, about, what, named, lines, my_line, scores = _verdict_text(board, move)
    except Exception as err:
        print(f"[chess] no deeper look: {err}"[:160])
        return
    old, new = first.split(".")[0], text.split(".")[0]
    rest = text.partition(". ")[2]
    good = ("Best", "Good", "Great", "Brilliant")
    if new in good:
        more = "" if old in good else "Looking deeper, your move is fine."
    elif old != new:
        more = f"Looking deeper, {new.lower()}. {rest}"  # WHY said: the first word was from the quick look
    else:
        more = rest[rest.find("Better is"):] if "Better is" in rest else rest
    _last.update(best=lines[0][2], mine=my_line, info=what, scores=scores, about=about, named=named, text=text)
    print(f"[chess] deeper: move={board.san(move)} | said={more!r}")
    if more and notify is not None and _last["seq"] == seq:
        line = ack.Line(more)
        line = _captioned(line, board, move, lines, my_line, what)
        notify(line)


def _after(board, move) -> str:
    after = board.copy(stack=False)
    after.push(move)
    return after.fen()


def _moved_on() -> int:
    """You have asked for something newer."""
    _last["seq"] += 1
    return _last["seq"]


def _short_drawback(board, move) -> str:
    wrong = drawback(board, move)
    if wrong.startswith("leaves the "):
        return f"Your {wrong.split()[2]} can be taken."
    return "Shuts in your bishop." if wrong else ""


def _them(board) -> str:
    return "Black" if board.turn else "White"  # chess.WHITE is True


def _say_move(board, move) -> str:
    """As speak(), but a pawn capture is "c takes d5"."""
    import chess
    text = speak(board, move)
    if board.piece_type_at(move.from_square) == chess.PAWN and board.is_capture(move):
        return chess.square_name(move.from_square)[0] + " " + text.removeprefix("pawn ").replace("takes back on", "takes")
    return text


def _challenges(board, move) -> str:
    """"it challenges their pawn on d5": your pawn now hits one of theirs."""
    import chess
    if board.piece_type_at(move.from_square) != chess.PAWN:
        return ""
    after = board.copy()
    after.push(move)
    hit = [s for s in after.attacks(move.to_square) if after.color_at(s) == after.turn and after.piece_type_at(s) == chess.PAWN]
    return f"it hits their {chess.square_name(hit[0])} pawn" if hit else ""


def _gain(board, move) -> str:
    """What the move does for you, in a few plain words ("it saves your bishop" style), each checked on the board.
    "" when there is nothing that plain to say."""
    import chess
    text = idea(board, move)
    if text == "it brings a piece into the game":
        return f"it brings your {NAMES[board.piece_type_at(move.from_square)]} out"
    if text.startswith("it attacks the "):
        return f"it attacks their {text.split()[3]}"
    if text != "Stockfish likes it best":
        return text
    if found := _challenges(board, move):
        return found
    after = board.copy()
    after.push(move)
    side, piece = board.turn, board.piece_type_at(move.from_square)
    for square in after.attacks(move.to_square):
        if after.color_at(square) == side and after.piece_type_at(square) != chess.KING and board.is_attacked_by(not side, square) \
                and move.from_square not in board.attackers(side, square):
            return f"it defends your {_thing(after, square)}"
    if piece == chess.PAWN and chess.square_name(move.to_square) in _CENTRE:
        return "it takes the centre"
    for square in after.pieces(chess.BISHOP, side):
        if square != move.to_square and len(board.attacks(square) & ~board.occupied_co[side]) == 0 \
                and len(after.attacks(square) & ~after.occupied_co[side]) > 0:
            return "it frees your bishop"
    return ""


def _thing(board, square) -> str:
    """"bishop", or "c4 pawn": a pawn needs its square to mean anything."""
    import chess
    piece = board.piece_type_at(square)
    return f"{chess.square_name(square)} pawn" if piece == chess.PAWN else NAMES[piece]


def _wins(board, line):
    """(piece, square) of yours that their reply in Stockfish's line wins, or None."""
    import chess
    if len(line) < 2:
        return None
    after = board.copy()
    after.push(line[0])
    reply = line[1]
    if not after.is_capture(reply):
        return None
    from . import chesswhy
    if chesswhy.exchange(after, reply.to_square) <= (VALUE[board.piece_type_at(line[0].to_square) or 1] if board.is_capture(line[0]) else 0):
        return None
    return after.piece_type_at(reply.to_square) or chess.PAWN, reply.to_square


def _yours_loses(board, move, my_line):
    """(piece, square) your move leaves to be won, from the board first and then from Stockfish's line."""
    from . import chesswhy
    left = chesswhy.loose(board, move)
    if left:
        square = left[0]
        after = board.copy()
        after.push(move)
        return after.piece_type_at(square), square
    return _wins(board, my_line)


def _about_better(board, move, best, best_line, my_line, best_score) -> str:
    """One concrete thing about why the better move is better. Every word comes from the board or Stockfish's lines."""
    import chess
    lost = _yours_loses(board, move, my_line)
    if lost:
        from . import chesswhy
        piece, square = lost
        after = board.copy()
        after.push(best)
        left = chesswhy.loose(board, best)
        keeps = square not in left and (_wins(board, best_line) or (0, None))[1] != square \
            and not any(after.piece_type_at(s) == piece for s in left)
        thing = f"{chess.square_name(square)} pawn" if piece == chess.PAWN else NAMES[piece]
        return f"It saves your {thing}." if keeps else f"Your move loses the {thing}."
    if best_score.is_mate() and best_score.mate() > 0:
        return "It forces mate."
    if drawback(board, move).startswith("shuts in") and not drawback(board, best).startswith("shuts in"):
        return "It keeps your bishop free."
    text = _gain(board, best)
    if text:
        return f"{text[0].upper()}{text[1:]}."
    if len(my_line) > 1:
        after = board.copy()
        after.push(move)
        return f"Yours allows {_say_move(after, my_line[1]).split(',')[0]}."
    return ""


def _reason(board, move, best, top, what, named, my_score, my_line, best_score, best_line) -> str:
    """One short concrete reason. The fuller explanation is on the captions, and "why?" says more."""
    if top:
        if what == "great" and named is not None:
            return "Only good move."
        text = _gain(board, move)
        if not text:
            after = board.copy()
            after.push(move)
            if after.is_game_over():
                return ""
            if len(my_line) > 1:
                reply = my_line[1]
            else:
                from . import chesswhy
                reply = chesswhy._best(after)
            return f"{_them(board)}'s best reply is {_say_move(after, reply).split(',')[0]}."
        text = "it develops a piece" if text.startswith("it brings your ") else text
        text = text.removeprefix("it is ").removeprefix("it ")  # said aloud, every word costs time
        return f"{text[0].upper()}{text[1:]}."
    if named is None:  # not checked yet: only what the board itself shows, the better move follows
        return _short_drawback(board, move)
    if my_score.is_mate() and my_score.mate() < 0:
        return "Yours allows mate."
    return _about_better(board, move, best, best_line, my_line, best_score)


_CENTRE = ("d4", "d5", "e4", "e5")


def answer_reason(board, move, reason: str) -> str:
    """Is the reason you gave with the move true on the board? "" when you gave none."""
    import chess
    t = chesstalk.normalise(reason).strip(" .!?")
    if not t:
        return ""
    after = board.copy()
    after.push(move)
    side, piece = board.turn, board.piece_type_at(move.from_square)
    home = 0 if side == chess.WHITE else 7
    said = lambda ok, yes, no: f"Yes, {yes}." if ok else f"No, {no}."
    if re.search(r"\bdevelop", t):
        return said(piece in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(move.from_square) == home,
                    "it develops a piece", "it develops no new piece")
    if re.search(r"\bcastl", t):
        ok = board.is_castling(move) or (chess.square_rank(move.from_square) == home and piece != chess.KING
                                         and board.has_castling_rights(side) and chess.square_file(move.from_square) in (1, 2, 3, 5, 6))
        return said(ok, "it helps you castle", "it does not help you castle")
    reach = after.attacks(move.to_square)
    if re.search(r"\b(?:cent(?:re|er)|middle)\b", t):
        ok = chess.square_name(move.to_square) in _CENTRE or any(chess.square_name(s) in _CENTRE for s in reach)
        return said(ok, "it fights for the centre", "it does not touch the centre")
    for pattern, colour, verb in ((r"\b(?:protect|defend|support|guard|cover)", side, "defend"),
                                  (r"\b(?:attack|threaten|pressur|target|hit|pin)", not side, "attack")):
        if not re.search(pattern, t):
            continue
        square = re.search(r"\b[a-h][1-8]\b", t)
        if square:
            return said(chess.parse_square(square[0]) in reach, f"it {verb}s {square[0]}", f"it does not {verb} {square[0]}")
        named = re.search(rf"\b({_PIECE_WORDS})\b", t)
        if named:
            hit = [s for s in reach if after.color_at(s) == colour and after.piece_type_at(s) == PIECES[named[1]]]
            where = f" on {chess.square_name(hit[0])}" if hit else ""
            return said(bool(hit), f"it {verb}s the {named[1]}{where}", f"it does not {verb} a {named[1]}")
    if re.search(r"\b(?:wins?|takes?|captures?|free)\b", t):
        from . import chesswhy
        gain = board.is_capture(move) and (VALUE[board.piece_type_at(move.to_square) or 1] - chesswhy.exchange(after, move.to_square)) > 0
        return said(gain, "it wins material", "it wins no material")
    return "I can't check that reason on the board."


def _given_reason(said: str) -> str:
    """The part of your sentence that says why."""
    text = chesstalk.normalise(said)
    if found := REASON.search(text):
        return text[found.end():]
    found = _PURPOSE.search(text)
    return found[0] if found else ""


def _verdict_text(board, move, said=""):
    """(what you hear, what "why?" is about, label, the best move named, lines, your line, (your score, the best score)).
    You hear the verdict word, the better move and one short reason. The word is pre-recorded (jarvis/ack.py), so it starts
    while the rest is still being read."""
    my_score, my_line, best_score = score_for(board, move)
    lines = lines_for(board)
    best_move = lines[0][0]
    lines = [(best_move, best_score, lines[0][2])] + lines[1:]
    what = label(board, move, lines, my_score, my_line)
    tie = move != best_move and tied(best_score, my_score)
    _count(board.fen(), move == best_move or tie)
    top = move == best_move or tie or what in ("best", "great", "brilliant")
    mates = my_score.is_mate() or best_score.is_mate()
    cost = 0.0 if top or mates else (best_score.score() - my_score.score()) / 100
    ahead = not top and (my_score.mate() > 0 if my_score.is_mate() else my_score.score() >= AHEAD)
    lead = what.capitalize()
    if what == "good" and cost >= DEAR:  # WHY: far ahead or far behind, a big loss hardly moves the winning chances
        lead = "Still winning" if ahead else "Inaccuracy"
    named = best_move if is_settled(board) and checked(board, move) else None  # a better move is named only after the deeper look
    if tie or (top and (named is None or what == "good")):
        lead = "Good" if tie or named is None else "Best"
    reason = _reason(board, move, best_move, top, what, named, my_score, my_line, best_score, lines[0][2])
    better = f"Better is {_say_move(board, best_move)}." if named is not None and not top else ""
    yours = answer_reason(board, move, _given_reason(said))
    text = " ".join(x for x in (f"{lead}.", yours, better, reason) if x)
    best = f" Best is {speak(board, best_move)}." if named is not None and named != move else ""
    about = f"{speak(board, move).capitalize()}.{best} {reason}".strip()
    return text, about, what, named, lines, my_line, (my_score, best_score)


def looked_deeper() -> str:
    """"I looked deeper: X is better, because..." when the best move named for your last verdict has changed since."""
    board, named = _last["board"], _last.get("named")
    entry = _cache.get(board.fen()) if board is not None else None
    if named is None or not entry or not entry["settled"] or entry["lines"][0][0] == named:
        return ""
    best, best_score, line = entry["lines"][0]
    old = next((score for first, score, _ in entry["lines"] if first == named), None)
    if old is not None and tied(best_score, old):
        return ""
    _last.update(named=best, best=line)
    return f"I looked deeper: {speak(board, best).split(',')[0]} is better than {speak(board, named).split(',')[0]}, because it {purpose(board, best)}."


def judge_last():
    """"Is that good or brilliant?": the move you have just played."""
    found = read_page()
    stack = list(found.board.move_stack)
    if _fresh_verdict() and _last["named"] is not None and (not stack or _last["mine"][0] in stack[-2:]):
        changed = looked_deeper()
        return _said(res.ok, changed or _last["text"], ("Stockfish",))
    if not stack:
        return _said(res.asked, "I see no move of yours to judge yet. Say your move.")
    board = found.board.copy()
    move = board.pop()
    if board.move_stack:  # the computer has replied: yours is the one before
        move = board.pop()
    return judge(board, move)


def _fresh_verdict():
    return _last["board"] is not None and time.monotonic() - _last["at"] <= WHY_WINDOW


def _squares(squares) -> str:
    import chess
    names_ = [chess.square_name(s) for s in squares]
    return names_[0] if len(names_) == 1 else f"{', '.join(names_[:-1])} and {names_[-1]}"


def purpose(board, move) -> str:
    """What the move is for, in a few words, from the board alone."""
    import chess
    text = idea(board, move)
    if text != "Stockfish likes it best":
        return text.removeprefix("it ")
    after = board.copy()
    after.push(move)
    piece = board.piece_type_at(move.from_square)
    centre = [s for s in after.attacks(move.to_square) if chess.square_file(s) in (2, 3, 4, 5) and chess.square_rank(s) in (2, 3, 4, 5)
              and (piece != chess.PAWN or after.color_at(s) is None or after.color_at(s) == board.turn)]
    if piece == chess.PAWN and centre:
        return f"supports {_squares(centre[:2])}"
    if piece in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(move.from_square) in (0, 7):
        return "brings a piece into the game"
    return f"eyes {_squares(centre[:2])}" if centre else "is a quiet move that changes little at once"


def drawback(board, move) -> str:
    """The main thing wrong with it: a piece left to be taken, else a bishop it shuts in. "" when there is none."""
    import chess
    after = board.copy()
    after.push(move)
    side = board.turn
    from . import chesswhy
    moved = after.piece_at(move.to_square)
    taken = VALUE[board.piece_type_at(move.to_square) or 1] if board.is_capture(move) else 0
    if moved.piece_type != chess.KING and chesswhy.exchange(after, move.to_square) > taken:
        return f"leaves the {NAMES[moved.piece_type]} on {chess.square_name(move.to_square)} to be taken"
    for square in after.pieces(chess.BISHOP, side):
        if chess.square_rank(square) == (0 if side == chess.WHITE else 7) and square != move.to_square \
                and len(board.attacks(square) & ~board.occupied_co[side]) > len(after.attacks(square) & ~after.occupied_co[side]):
            return f"shuts in the {chess.square_name(square)} bishop"
    return ""


def why(said=""):
    """About exactly what you said: the move, piece, square or claim in it, checked on the board."""
    from . import chesswhy
    if not _fresh_verdict() and not chesswhy.claim(said):
        return None
    _moved_on()  # this answer names the best move itself
    slow = threading.Timer(CHECKING, lambda: notify and notify("Checking."))
    slow.daemon = True
    slow.start()
    try:
        found = read_page()  # still a page where help is allowed
        if not _fresh_verdict():
            text = chesswhy.position_answer(said, found.board, _last["about"]) or "Say your move first, and then ask me why."
            _last["about"] = text
            return _said(res.ok, text, ("the board",))
        board = _last["board"]
        move, phrase = chesswhy.named_move(said, board)
        if phrase and move is None:
            now = read_page(fresh=True).board
            if now.fen() != board.fen() and chesswhy.named_move(said, now)[0] is not None:
                board_, moves = _find_move(said, now)
                if len(moves) == 1:
                    return judge(board_, moves[0])
            return _said(res.asked, NOT_LATEST)
        unnamed = _last["named"] is None
        settle(board)
        changed = looked_deeper()
        entry = _cache.get(board.fen())
        if entry:
            best, best_score, line = entry["lines"][0]
            mine = _last["mine"][0]
            my_score, my_line, best_score = score_for(board, mine)
            _last.update(best=line, scores=(my_score, best_score), mine=my_line, named=best)
            if unnamed:  # the first time a best move is named for this verdict: label it from the settled look
                _last["info"] = label(board, mine, [(best, best_score, line)] + entry["lines"][1:], my_score, my_line)
        second = entry["lines"][1][0] if entry and len(entry["lines"]) > 1 else None
        text = chesswhy.explain(said, board, _last["mine"], _last["best"], _last["scores"], _last["info"], _last["about"], second)
        _last["about"] = text
        return _said(res.ok, f"{changed} {text}".strip(), ("Stockfish",))
    finally:
        slow.cancel()


def show_line():
    if not _fresh_verdict():
        return None
    read_page()
    walk, said = _last["board"].copy(), []
    for move in _last["best"][:5]:
        said.append(speak(walk, move))
        walk.push(move)
    return _said(res.ok, f"The main line is {', then '.join(said)}.", ("Stockfish's line",))


def hint():
    _moved_on()
    board = read_page().board
    if board.is_game_over():
        return _said(res.asked, "That game is over, so there is nothing to hint at.")
    if _hints["fen"] != board.fen():
        _hints.update(fen=board.fen(), step=0)
    settle(board)
    lines = lines_for(board)
    best = lines[0][0]
    _hints["step"] = min(3, _hints["step"] + 1)
    if _hints["step"] == 1:
        kind = "a check" if board.gives_check(best) else "a capture" if board.is_capture(best) else "a quiet move, so look at what it threatens"
        deeper = "Look deeper here. " if len(lines) > 1 and chance(lines[0][1]) - chance(lines[1][1]) >= 10 else ""
        return _said(res.ok, f"{deeper}Scan checks, captures and threats: the best move is {kind}.", ("Stockfish",))
    if _hints["step"] == 2:
        return _said(res.ok, f"It is your {NAMES[board.piece_type_at(best.from_square)]}.", ("Stockfish",))
    return _said(res.ok, f"The move is {speak(board, best)}.", ("Stockfish",))


def look():
    _moved_on()
    found = read_page()
    board, sans = found.board, found.sans
    if board.is_game_over():
        return _said(res.asked, "That game is over.")
    lines = lines_for(board)
    critical = len(lines) > 1 and chance(lines[0][1]) - chance(lines[1][1]) >= 10
    deeper = critical or random.random() < 0.15  # in quiet positions too, so the words give nothing away
    return _said(res.asked, ("Look deeper here. " if deeper else "") + f"I see the board{f' after {sans[-1]}' if sans else ''}. What is your move, and why?")


def score():
    stats = _stats()
    n = stats["positions"]
    return _said(res.ok, f"You have found the best move {stats['found']} times in {n} position{'' if n == 1 else 's'}.", ("your saved count",))


_UNFINISHED = re.compile(r"\b(?:my move is|i(?:'m| am)? going to (?:play|push|move)|i played|i(?: will|'ll) play|i(?:'m| am) thinking(?: of| about)?)"
                         r"[\s,.…-]*(?:(?:the|a|my|um+|uh+)[\s,.…-]*)*$", re.I)


def unfinished(text: str) -> bool:
    """"My move is" with no move yet: the rest is still coming."""
    return bool(_UNFINISHED.search(text or ""))


def wait_for_rest():
    _moved_on()
    reply = _said(res.asked, "")
    reply.silent = True  # nothing is said: your next words finish the sentence
    return reply


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z' ]", " ", (text or "").lower()).replace("jarvis", " ").split())


_CHESS_WORD = re.compile(rf"\b(?:{chesstalk.PIECE}|move|brilliant|blunder|mistake|inaccuracy|great|castl\w+|line|square)\b|[a-h][1-8]")


def _asks_why(said: str) -> bool:
    """"Why?", "why though", "why is it brilliant", "why not e4" - not "why is the sky blue"."""
    t = chesstalk.normalise(said)
    if not re.search(r"\bwhy\b", t):
        return False
    return bool(_CHESS_WORD.search(t) or re.search(r"\bwhy(?: ?,)?(?: (?:though|not|is that|is it|so|that|was that))?\b[\s,.?!]*(?:$|though\b|because\b|i thought\b)|"
                                                   r"^\W*(?:but |and |so |no,? )*why(?: not| is that| though)", t))


def _about_board(said: str) -> bool:
    """You state something about a piece: defended, blocked, attacked, better. Or you say the verdict is wrong."""
    from . import chesswhy
    t = chesstalk.normalise(said)
    if chesstalk._OTHER.search(t) or re.search(r"\?\s*$", t) and re.search(r"\bis (?:this|that) (?:a )?good\b", t):
        return False
    stated = chesswhy.claim(said)
    piece = re.search(rf"\b{chesstalk.PIECE}\b", t)
    if stated and piece:
        return True
    return _fresh_verdict() and bool(chesswhy.disputes(said) or (stated and re.search(r"\b(?:that|it|this)(?:'s| is| was)?\b", t)))


def _ask(t: str, original: str):
    """What these words ask the coach to do, as a function not yet called. None = not for the coach."""
    said = original or t
    if unfinished(said):
        return wait_for_rest
    if re.search(r"\bshow (me )?the (main )?line\b", t):
        return show_line if _fresh_verdict() else None
    if _fresh_verdict() and _asks_why(said) and not (MY_MOVE.search(said) and not re.search(r"^\W*why\b", t)):
        return functools.partial(why, said)  # also when you add your own reason
    if _fresh_verdict() and re.search(r"\b(?:what|how) about\b", t) and chesstalk.names_a_move(said) and not MY_MOVE.search(said):
        return functools.partial(why, said)
    if _about_board(said) and not MY_MOVE.search(said):
        return functools.partial(why, said)  # "that pawn is defended twice": checked on the board, never left to a model
    # asking for the best move IS asking for a hint: Gemini must never guess it
    if re.fullmatch(r"(give me )?(a |another |the next )?hint|next hint", t) or \
            (re.search(r"\bbest move\b|\bwhat should i (play|do)\b", t) and not chesstalk.names_a_move(said)):
        return hint
    if re.fullmatch(r"coach me|look at (the|this|my) (board|position|game)", t):
        return look
    if re.fullmatch(r"how many (moves|best moves) (have i|did i) f(ind|ound)|my chess score", t):
        return score
    if re.search(r"\b(is|was) (that|this|it)\b.*\b(good|bad|brilliant|great|best|blunder|mistake)\b|\bgood or brilliant\b", t) \
            and not chesstalk.names_a_move(said):
        return judge_last
    m = MY_MOVE.search(said)
    if m and m.group(1).strip():
        return lambda: verdict(m.group(1))
    if _fresh_verdict() and not chesstalk.names_a_move(said) and re.search(rf"\b{chesstalk.PIECE}\b", t):
        return functools.partial(why, said)  # "what about the bishop": talk about the verdict you just got
    if chesstalk.is_talk(said):
        return lambda: verdict(said)
    return None


_SPAR_TITLE = re.compile(r"repertoire|\bspar\b", re.I)


def _on() -> bool:
    """Switched on, or your Spar page is in front: that starts the coach by itself."""
    from . import features
    return features.on("chess") or bool(_SPAR_TITLE.search(sight.foreground_title()))


def _chess_in_front() -> bool:
    """A chess page is really in front. The only time the coach does anything, also when you switched it on by hand."""
    title = sight.foreground_title()
    return bool(title) and chesspage.chess_title(title)


def _chess_followup(text: str) -> bool:
    """Chess words about a verdict you just got: the coach's, whatever window is in front. A model never explains chess."""
    return _fresh_verdict() and bool(_CHESS_WORD.search(chesstalk.normalise(text))) and (_asks_why(text) or _about_board(text))


def owns(text: str) -> bool:
    """These words are for the coach: Gemini's voice is held back until this PC has answered."""
    if not _on() or not (_chess_in_front() or _chess_followup(text)):
        return False
    return _ask(_plain(text), text) is not None


def listening() -> bool:
    """True while the coach is on and a chess page is in front: then this PC's own hearing is used on your words too, and
    chatter is left unanswered. In any other app he behaves as if there were no coach."""
    return _on() and _chess_in_front()


def _run(ask):
    def todo():
        _asking.set()
        try:
            return ask()
        except chesspage.Refused as err:
            return _said(res.failed, str(err), ("the page in front",))
        except NoBoard as err:
            return _said(res.failed, str(err), (err.why or "no board", "the tab title"))
        except Unclear as err:
            text = str(err)
            return _said(res.failed, f"I cannot judge that: {text}.", (text, "the page and Stockfish"))
        except Exception as err:  # engine crashed or was not a chess engine
            close()
            return _said(res.failed, "Stockfish or the board failed, so I cannot judge that.", (str(err)[:100], "Stockfish"))
        finally:
            _asking.clear()
    return todo


def _either(first: str, second: str, one, two):
    """Both hearings ask for a move: the legal one wins; two different legal ones and you are asked."""
    board = read_page().board
    found = []
    for said in (first, second):
        match = MY_MOVE.search(said)
        start, moves = _find_move(match.group(1) if match and match.group(1).strip() else said, board)
        found.append((start, moves))
    (board1, moves1), (board2, moves2) = found
    # WHY: a square or file either hearing caught must fit: the other one may have dropped it
    for said, mine_, other in ((first, moves1, moves2), (second, moves2, moves1)):
        where = named_from(_words(said))
        if where and not mine_ and other and not all(_stands(m, where) for m in other):
            return verdict(said)
    # WHY: one hearing says knight and no knight can go there: the other hearing's pawn move must not be judged in its place
    for said, mine_, board_, other in ((first, moves1, board1, moves2), (second, moves2, board2, moves1)):
        if said_knight(said) and not mine_ and all(board2.piece_type_at(m.from_square) == 1 for m in other):
            return verdict(said)
    if not moves1 and not moves2:
        return one()
    if not moves1:
        return two()
    if not moves2:
        return one()
    both = [m for m in moves1 if m in moves2]
    if both:
        return judge(board1, both[0], first) if len(both) == 1 else one()
    if len(moves1) > 1 or len(moves2) > 1:
        return one() if len(moves1) == 1 else two()
    choices = {speak(board1, moves1[0]): (board1, moves1[0]), speak(board2, moves2[0]): (board2, moves2[0])}

    def chosen(name):
        return _run(lambda: judge(*choices[name]))()
    return _said(res.asked, names.ask(list(choices), chosen))


def heard(google: str, mine: str):
    """Live, coach on: Google's words and this PC's own words for one sentence. A function that answers it, or None."""
    one, two = _ask(_plain(google), google), _ask(_plain(mine), mine) if mine else None
    if one is None and two is None:
        return None
    if wait_for_rest in (one, two):  # one hearing may already have the move
        other = two if one is wait_for_rest else one
        if other is None or other is wait_for_rest:
            return _run(wait_for_rest)
    moves = [chesstalk.names_a_move(t) for t in (google, mine)]
    fixed = (why, show_line, hint, look, score, judge_last, wait_for_rest)
    plain = all(getattr(ask, "func", ask) not in fixed for ask in (one, two))
    if one is not None and two is not None and all(moves) and plain:
        return _run(lambda: _either(google, mine, one, two))
    if one is None or (two is not None and moves[1] and not moves[0]):
        return _run(two)
    return _run(one)


def sure(google: str):
    """Google's words alone are enough (one legal move, or a question about the board): the answer, else None, and then
    this PC hears the sentence too. This keeps a verdict fast."""
    ask = _ask(_plain(google), google)
    if ask is None or ask is wait_for_rest:
        return None
    if getattr(ask, "func", ask) in (why, show_line, hint, look, score, judge_last):
        return _run(ask)
    match = MY_MOVE.search(google)
    said = match.group(1) if match and match.group(1).strip() else google
    try:
        found = read_page()
    except Unclear:
        return None
    board, moves = _find_move(said, found.board)
    if len(moves) != 1 or (found.over and board.fen() == found.board.fen()):
        return None
    return _run(lambda: judge(board, moves[0], google))


def overheard(text: str, saying: str):
    """Heard by this PC while he was still talking: the job that judges it when it is a new move from you, else None.
    `saying` is what he is saying, so his own words coming back through the mic are never taken for yours."""
    if not text or not listening() or not chesstalk.names_a_move(text) or _asks_why(text):
        return None
    ask = _ask(_plain(text), text)
    if ask is None or getattr(ask, "func", ask) in (why, show_line, hint, look, score, judge_last, wait_for_rest):
        return None
    if not MY_MOVE.search(text):  # he never says "my move is"; anything else must not be made of his words
        square = re.compile(chesstalk.SQUARE)
        if _plain(text) in _plain(saying) or set(square.findall(chesstalk.normalise(text))) & set(square.findall(chesstalk.normalise(saying))):
            return None
    return _run(ask)


def for_him(text: str) -> bool:
    """Chess, a command or a clear question. With the coach on, everything else is left unanswered."""
    from . import localcmd
    return chesstalk.is_for_him(text) or localcmd.matches(text)


def job(t: str, original: str = ""):
    """Only called while the chess coach is on. None = no chess page in front, or not a chess sentence."""
    if not (_chess_in_front() or _chess_followup(original or t)):
        return None
    ask = _ask(t, original)
    return _run(ask) if ask else None


def off_job(t: str, original: str = ""):
    """The coach is off and you talk about a move: say so and offer to turn it on. None = not about a move."""
    if not chesstalk.is_move_talk(original or t):
        return None

    def offer():
        def turn_on(_choice):
            from . import features
            return features.try_local("turn on chess coach")
        question = "The chess coach is off, so I cannot judge chess moves. Turn on the chess coach?"
        names.ask(["the chess coach"], turn_on)
        return _said(res.asked, question)
    return offer


def try_local(t: str, original: str = ""):
    todo = job(t, original)
    return todo() if todo else None
