"""Live chess coach: on your Spar page, and on Lichess or Chess.com against their computer or on their analysis boards
(chesspage.py decides; a person or a BOT is always refused). You say your move and why; Stockfish on this PC judges it.

It reads the move list as text from the browser, rebuilds the board with python-chess and never clicks, types or moves a
piece. While the coach is on and your game page is in front, Stockfish gets the answers ready before you ask. Nothing it
finds is shown or said until you have said your move or asked for a hint."""
import json
import random
import re
import shutil
import subprocess
import sys
import threading
import time

from . import chesspage, config, sight, uia, winfocus
from . import result as res
from .chesspage import Unclear

MOVETIME, CHECKTIME = 0.7, 0.2  # seconds: the best lines, and one move you named that was not ready
LIKELY = 16  # moves scored in advance besides the best lines
WATCH_TITLES = re.compile(r"repertoire|drill|claude|lichess|chess\.com", re.I)  # other pages are never read in the background
WHY_WINDOW = 300.0  # "why?" means the chess move only this long after a verdict
PIECES = {"knight": 2, "bishop": 3, "rook": 4, "queen": 5, "king": 6, "pawn": 1}
NAMES = {value: name for name, value in PIECES.items()}
VALUE = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9, 6: 0}
MY_MOVE = re.compile(r"\b(?:my move is|i(?:'m| am)? going to play|i(?:'m| am) thinking(?: of| about)?|i (?:want|would like|plan) to play|"
                     r"i'?d play|i would play|i will play|i'?ll play|i played|coach my move)\b(.*)", re.I | re.S)
REASON = re.compile(r"\b(?:because|since|so that|as it|as he|which|cause)\b", re.I)

_last = {"at": 0.0, "board": None, "best": None, "mine": None, "info": None}
_hints = {"fen": None, "step": 0}
_engine = {"it": None}
_cache = {}  # fen -> {"lines": [...], "moves": {uci: (score, line)}}: only for the position it was worked out for
_lock = threading.RLock()  # one Stockfish, one question at a time
_asking = threading.Event()  # you are waiting for an answer: the background stands back
_watch = {"thread": None, "stop": None}
_reader = uia.PageReader()


# ---------- your words -> one legal move ----------
def _say_square(text):
    return re.sub(r"\b([a-h])\s+([1-8])\b", r"\1\2", text)


def parse_move(said: str, board):
    """(legal moves that fit your words). One = understood; several = which one; none = not legal here."""
    import chess
    text = REASON.split(said.lower())[0]
    for heard, meant in (("night", "knight"), ("nite", "knight"), ("horse", "knight"), ("captures", "takes"), ("capture", "takes"),
                         ("see", "c"), ("be", "b")):
        after = r"(?=\s*(?:[1-8]|one|two|three|four|five|six|seven|eight)\b)" if heard in ("see", "be") else r"\b"  # "see three" = c3
        text = re.sub(rf"\b{heard}{after}", meant, text)
    for word, digit in zip("one two three four five six seven eight".split(), "12345678"):
        text = re.sub(rf"(?<=\b[a-h])\s*{word}\b", digit, text)
    text = _say_square(re.sub(r"[,.!?]", " ", text))
    if re.search(r"\bcastl|\bo ?-? ?o\b", text):
        long_side = bool(re.search(r"queen|long|o-o-o", text))
        moves = [m for m in board.legal_moves if board.is_castling(m) and (chess.square_file(m.to_square) == 2) == long_side]
        return moves
    squares = re.findall(r"[a-h][1-8]", text)
    piece = next((PIECES[w] for w in re.findall(r"knight|bishop|rook|queen|king|pawn", text)), None)
    if piece is None:
        for token in re.findall(r"\b(?:[nbrqk]?[a-h]?[1-8]?x?[a-h][1-8](?:=?[qrbn])?)\b", text):  # "nf3", "exd5"
            for san in (token, token[0].upper() + token[1:]):
                try:
                    return [board.parse_san(san)]
                except ValueError:
                    pass
    if not squares:
        return []
    to, takes = chess.parse_square(squares[-1]), "takes" in text
    if piece is None and not takes:
        piece = 1
    moves = [m for m in board.legal_moves if m.to_square == to and (piece is None or board.piece_type_at(m.from_square) == piece)]
    if takes:
        moves = [m for m in moves if board.is_capture(m)]
    if len(moves) > 1:  # "rook a d1", "the knight on b1 to d2"
        before = text[: text.rfind(squares[-1])]
        hint = re.findall(r"\b([a-h])([1-8])?\b", before)
        if hint:
            file, rank = hint[-1]
            moves = [m for m in moves if chess.square_name(m.from_square).startswith(file + rank)] or moves
    queens = [m for m in moves if m.promotion in (None, chess.QUEEN)]
    return queens or moves


def speak(board, move) -> str:
    """"knight takes e5, check"."""
    import chess
    if board.is_castling(move):
        text = "castle " + ("queen side" if chess.square_file(move.to_square) == 2 else "king side")
    else:
        text = NAMES[board.piece_type_at(move.from_square)]
        text += (" takes " if board.is_capture(move) else " to ") + chess.square_name(move.to_square)
        if move.promotion:
            text += " making a " + NAMES[move.promotion]
    after = board.copy()
    after.push(move)
    return text + (", mate" if after.is_checkmate() else ", check" if after.is_check() else "")


# ---------- the page -> a board ----------
def extract(text: str):
    """The board and moves from the Spar page's text. Raises Unclear."""
    found = chesspage.read("", text)
    return found.board, found.sans


def front():
    """(handle, title) of the window in front."""
    return winfocus.front(), sight.foreground_title()


def page():
    """(title, text) of the browser page in front. Never brings a window forward: you must be on the page yourself."""
    handle, title = front()
    if sys.platform == "win32" and not winfocus.is_browser(title):
        raise Unclear("your game page is not in front")
    if chesspage.kind(title) == "blocked" and chesspage.why_blocked(title, "") == chesspage.PERSON:
        return title, ""  # a person's game is not even read
    text = _reader.read(handle) or uia.page_text(handle)
    if front()[1] != title:
        raise Unclear("the page changed while I was reading it")
    if not text:
        raise Unclear("I could not read the browser page")
    return title, text


def read_page():
    """The position in front, after the check that help is allowed there. Runs again for every question and every move."""
    title, text = page()
    try:
        return chesspage.read(title, text)
    except chesspage.Refused:
        _forget()
        raise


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
        it.configure({"Threads": 1})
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
    _last.update(at=0.0, board=None, best=None, mine=None, info=None)
    _hints.update(fen=None, step=0)


def analyse(board):
    """The two best lines: [(move, score for the side to move, line), ...]."""
    import chess.engine
    infos = engine().analyse(board, chess.engine.Limit(time=MOVETIME), multipv=2)
    return [(i["pv"][0], i["score"].pov(board.turn), i["pv"]) for i in infos]


def analyse_move(board, move):
    import chess.engine
    info = engine().analyse(board, chess.engine.Limit(time=CHECKTIME), root_moves=[move])
    return info["score"].pov(board.turn), info["pv"]


def lines_for(board):
    with _lock:
        fen = board.fen()
        if fen not in _cache:
            _cache[fen] = {"lines": analyse(board), "moves": {}}
        return _cache[fen]["lines"]


def score_for(board, move):
    """(score, line) for one move: already known from the best lines or worked out in advance, else checked now."""
    with _lock:
        for first, score, line in lines_for(board):
            if first == move:
                return score, line
        known = _cache[board.fen()]["moves"]
        if move.uci() not in known:
            known[move.uci()] = analyse_move(board, move)
        return known[move.uci()]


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
        found = read_page()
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
        known = {first.uci() for first, _, _ in lines_for(board)} | set(_cache[board.fen()]["moves"])
        for move in likely(board):
            if move.uci() not in known:
                score_for(board, move)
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
    """Do you end up at least two pawns of material down after the next exchanges of Stockfish's own line?"""
    after, before = board.copy(), material(board, board.turn)
    for move in line[:4]:
        after.push(move)
    return material(after, board.turn) <= before - 2


def label(board, move, lines, my_score, my_line) -> str:
    best_move, best_score, _ = lines[0]
    best, mine = chance(best_score), chance(my_score)
    second = chance(lines[1][1]) if len(lines) > 1 else 0.0
    loss = max(0.0, best - mine)
    top = move == best_move or loss < 1
    if top and len(lines) > 1 and loss <= 2 and mine >= 45 and second < 80 and sacrifices(board, my_line):
        return "brilliant"
    if move == best_move and len(lines) > 1 and best - second >= 10:
        return "great"
    if top:
        return "best"
    if best >= 90 and mine < 70:
        return "missed win"
    if loss >= 20:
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


def verdict(said: str):
    found = read_page()
    board, sans = found.board, found.sans
    where_now = f" after {sans[-1]}" if sans else " here"
    board, moves = _find_move(said, board)
    if found.over and board.fen() == found.board.fen():
        return _said(res.asked, "That game is over, so there is no move to judge.")
    if not moves:
        return _said(res.asked, f"I cannot find that legal move{where_now}. Say the piece and the square.")
    if len(moves) > 1:
        import chess
        where = " or ".join(chess.square_name(m.from_square) for m in moves)
        return _said(res.asked, f"Which one, from {where}?")
    move = moves[0]
    lines = lines_for(board)
    best_move, best_score, _ = lines[0]
    my_score, my_line = score_for(board, move)
    what = label(board, move, lines, my_score, my_line)
    _count(board.fen(), move == best_move)
    _last.update(at=time.monotonic(), board=board, best=lines[0][2], mine=my_line, info=what)
    name = speak(board, move)
    if move == best_move or what in ("best", "great", "brilliant"):
        first = f"{what.capitalize()}: {name} is {'the only good move' if what == 'great' else 'the move'}."
        reason = idea(board, move)
        second = "" if reason in ("it is mate", "it gives check") else f" {reason.capitalize()}."
        return _said(res.ok, first + second, ("Stockfish",))
    article = {"inaccuracy": "an ", "mistake": "a ", "blunder": "a ", "missed win": "a "}.get(what, "")
    text = (f"{name.capitalize()} is {article}{what}. {with_idea(board, best_move, 'Best is ' + speak(board, best_move))} "
            f"{missed(board, move, best_move, my_score, my_line, best_score)}")
    return _said(res.ok, text, ("Stockfish",))


def _fresh_verdict():
    return _last["board"] is not None and time.monotonic() - _last["at"] <= WHY_WINDOW


def why():
    if not _fresh_verdict():
        return None
    read_page()  # still a page where help is allowed
    board, line = _last["board"], _last["best"]
    walk, said = board.copy(), []
    for move in line[:5]:
        said.append(speak(walk, move))
        walk.push(move)
    return _said(res.ok, f"The main line is {', then '.join(said)}.", ("Stockfish's line",))


def hint():
    board = read_page().board
    if board.is_game_over():
        return _said(res.asked, "That game is over, so there is nothing to hint at.")
    if _hints["fen"] != board.fen():
        _hints.update(fen=board.fen(), step=0)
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


def _ask(t: str, original: str):
    m = MY_MOVE.search(original)
    if m:
        return lambda: verdict(m.group(1))
    if re.fullmatch(r"why( is that| not)?", t):
        return why if _fresh_verdict() else None  # any other "why" is Gemini's
    # asking for the best move IS asking for a hint: Gemini must never guess it
    if re.fullmatch(r"(give me )?(a |another |the next )?hint|next hint|what(s| is|'s) the best move( here)?|what should i (play|do)( here)?", t):
        return hint
    if re.fullmatch(r"coach me|look at (the|this|my) (board|position|game)", t):
        return look
    if re.fullmatch(r"how many (moves|best moves) (have i|did i) f(ind|ound)|my chess score", t):
        return score
    return None


def owns(text: str) -> bool:
    """These words are for the coach: Gemini's voice is held back until this PC has answered."""
    from . import features
    return features.on("chess") and _ask(" ".join(re.sub(r"[^a-z' ]", " ", text.lower()).replace("jarvis", " ").split()), text) is not None


def job(t: str, original: str = ""):
    """Only called while the chess coach is on. None = not a chess sentence."""
    ask = _ask(t, original)
    if ask is None:
        return None

    def todo():
        _asking.set()
        try:
            return ask()
        except chesspage.Refused as err:
            return _said(res.failed, str(err), ("the page in front",))
        except Unclear as err:
            text = str(err)
            return _said(res.failed, f"I cannot judge that: {text}.", (text, "the page and Stockfish"))
        except Exception as err:  # engine crashed or was not a chess engine
            close()
            return _said(res.failed, "Stockfish or the board failed, so I cannot judge that.", (str(err)[:100], "Stockfish"))
        finally:
            _asking.clear()
    return todo


def try_local(t: str, original: str = ""):
    todo = job(t, original)
    return todo() if todo else None
