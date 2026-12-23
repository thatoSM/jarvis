"""Live chess coach for the Spar page. You say your move and why; Stockfish (on this PC) judges it in three short sentences.

It reads the move list as text from the browser, rebuilds the board with python-chess and never touches the page. Every
evaluation and line comes from Stockfish. It only reads the Spar drill page, never a live game against a person."""
import json
import random
import re
import shutil
import subprocess
import sys
import time

from . import config
from . import result as res

MOVETIME, CHECKTIME = 0.7, 0.35  # seconds: the whole answer has to reach your ears in under 2 s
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


class Unclear(Exception):
    """The board cannot be trusted; the message says why."""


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
    import chess
    if "Spar" not in text or "Resign" not in text:
        raise Unclear("I do not see your Spar page in the browser")
    part = text[text.rfind("Resign") + len("Resign"):]
    part = re.split(r"Game check|How the mentor|Final position", part)[0].replace("(book ends)", " ")
    start = re.search(r"(?<![\d.])(\d+)\.(\.\.)?", part)
    if not start:
        raise Unclear("I see no moves yet, so I cannot be sure of the position")
    if start.group(1) != "1" or start.group(2):
        raise Unclear("this game starts from a set position, which the move list alone does not describe")
    board, sans = chess.Board(), []
    for token in re.sub(r"\d+\.(\.\.)?", " ", part[start.start():]).split():
        if not re.fullmatch(r"(O-O(-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](=[QRBN])?)[+#]?", token):
            break  # the plan text under the list
        try:
            board.push_san(token)
        except ValueError:
            raise Unclear(f"the move list does not add up at move {board.fullmove_number}")
        sans.append(token)
    if not sans:
        raise Unclear("I could not read the move list")
    return board, sans


def page_text():
    """The text of the browser page in front, or None."""
    from . import sight, uia, winfocus
    from .tools import tabs
    handle = tabs._browser()
    if handle is None and sys.platform == "win32":
        return None
    title = (sight.foreground_title() or "").lower()
    if "lichess" in title or "chess.com" in title:
        raise Unclear("that is a chess site with real opponents, and I only coach on your Spar page")
    return uia.page_text(handle or winfocus.front())


def read_board():
    text = page_text()
    if not text:
        raise Unclear("I could not read the browser page")
    return extract(text)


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
    it, _engine["it"] = _engine["it"], None
    if it is not None:
        try:
            it.quit()
        except Exception:
            pass


def analyse(board):
    """The two best lines: [(move, score for the side to move, line), ...]."""
    import chess.engine
    infos = engine().analyse(board, chess.engine.Limit(time=MOVETIME), multipv=2)
    return [(i["pv"][0], i["score"].pov(board.turn), i["pv"]) for i in infos]


def analyse_move(board, move):
    import chess.engine
    info = engine().analyse(board, chess.engine.Limit(time=CHECKTIME), root_moves=[move])
    return info["score"].pov(board.turn), info["pv"]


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
    """A result whose words are exactly what you hear."""
    return word(text, *more, say=text)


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


def verdict(said: str):
    board, sans = read_board()
    moves = parse_move(said, board)
    if not moves and sans:  # you may have played it already
        earlier = board.copy()
        played = earlier.pop()
        if played in parse_move(said, earlier):
            board, moves = earlier, [played]
    if not moves:
        return _said(res.asked, f"I cannot find that legal move after {sans[-1]}. Say the piece and the square.")
    if len(moves) > 1:
        import chess
        where = " or ".join(chess.square_name(m.from_square) for m in moves)
        return _said(res.asked, f"Which one, from {where}?")
    move = moves[0]
    lines = analyse(board)
    best_move, best_score, _ = lines[0]
    my_score, my_line = (best_score, lines[0][2]) if move == best_move else analyse_move(board, move)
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


def why():
    board, line = _last["board"], _last["best"]
    if board is None or time.monotonic() - _last["at"] > WHY_WINDOW:
        return None
    walk, said = board.copy(), []
    for move in line[:5]:
        said.append(speak(walk, move))
        walk.push(move)
    return _said(res.ok, f"The main line is {', then '.join(said)}.", ("Stockfish's line",))


def hint():
    board, _ = read_board()
    if _hints["fen"] != board.fen():
        _hints.update(fen=board.fen(), step=0, lines=analyse(board))
    lines = _hints["lines"]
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
    board, sans = read_board()
    lines = analyse(board)
    critical = len(lines) > 1 and chance(lines[0][1]) - chance(lines[1][1]) >= 10
    deeper = critical or random.random() < 0.15  # in quiet positions too, so the words give nothing away
    return _said(res.asked, ("Look deeper here. " if deeper else "") + f"I see the board after {sans[-1]}. What is your move, and why?")


def score():
    stats = _stats()
    n = stats["positions"]
    return _said(res.ok, f"You have found the best move {stats['found']} times in {n} position{'' if n == 1 else 's'}.", ("your saved count",))


def _ask(t: str, original: str):
    m = MY_MOVE.search(original)
    if m:
        return lambda: verdict(m.group(1))
    if re.fullmatch(r"why( is that| not)?", t):
        return why
    if re.fullmatch(r"(give me )?(a |another |the next )?hint|next hint", t):
        return hint
    if re.fullmatch(r"coach me|look at (the|this|my) (board|position|game)", t):
        return look
    if re.fullmatch(r"how many (moves|best moves) (have i|did i) f(ind|ound)|my chess score", t):
        return score
    return None


def job(t: str, original: str = ""):
    """Only called while the chess coach is on. None = not a chess sentence."""
    ask = _ask(t, original)
    if ask is None:
        return None

    def todo():
        try:
            return ask()
        except Unclear as err:
            return _said(res.failed, f"I cannot judge that: {err}.", (str(err), "the Spar page and Stockfish"))
        except Exception as err:  # engine crashed or was not a chess engine
            close()
            return _said(res.failed, "Stockfish or the board failed, so I cannot judge that.", (str(err)[:100], "Stockfish"))
    return todo


def try_local(t: str, original: str = ""):
    todo = job(t, original)
    return todo() if todo else None
