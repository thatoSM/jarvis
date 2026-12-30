"""Stockfish on this PC, and what it says about one position. No state, no coaching: the chess tool asks, this answers."""
import os
import re
import shutil
import subprocess
import sys

from . import config

SECONDS = 0.8  # per search
NAMES = {1: "pawn", 2: "knight", 3: "bishop", 4: "rook", 5: "queen", 6: "king"}


def engine_path():
    if config.CHESS_ENGINE:
        return config.CHESS_ENGINE
    found = sorted((config.ROOT / "engines").rglob("stockfish*.exe" if sys.platform == "win32" else "stockfish*"))
    return str(found[-1]) if found else shutil.which("stockfish")


def parse_move(said: str, board):
    """The legal move written as SAN ("Nf3"), UCI ("g1f3") or two squares ("g1 to f3"), else None."""
    text = (said or "").strip().strip(".!?")
    for way in (board.parse_san, board.parse_uci):
        for tried in (text, text[:1].upper() + text[1:], text.lower().replace(" ", "")):
            try:
                return way(tried)
            except ValueError:
                pass
    squares = re.findall(r"[a-h][1-8]", text.lower())
    if len(squares) == 2:
        fits = [m for m in board.legal_moves if m.uci().startswith("".join(squares))]
        if fits:
            return fits[-1]  # a promotion: the queen is listed last or only
    return None


def speak(board, move) -> str:
    """"Nf3 (knight g1 to f3)"."""
    import chess
    piece = NAMES[board.piece_type_at(move.from_square)]
    return f"{board.san(move)} ({piece} {chess.square_name(move.from_square)} to {chess.square_name(move.to_square)})"


def position(board) -> str:
    """The board in words."""
    import chess
    sides = []
    for colour, name in ((chess.WHITE, "White"), (chess.BLACK, "Black")):
        pieces = (f"{NAMES[p]} {', '.join(chess.square_name(s) for s in board.pieces(p, colour))}" for p in range(6, 0, -1) if board.pieces(p, colour))
        sides.append(f"{name}: {'; '.join(pieces)}.")
    return " ".join(sides)


def pawns(score) -> str:
    if score.is_mate():
        return f"mate in {abs(score.mate())} {'for' if score.mate() > 0 else 'against'} the side to move"
    return f"{score.score() / 100:+.1f} for the side to move"


def chance(score) -> float:
    """Winning chance 0..100 (the curve lichess uses)."""
    if score.is_mate():
        return 100.0 if score.mate() > 0 else 0.0
    return 50 + 50 * (2 / (1 + 2.718281828 ** (-0.00368208 * score.score())) - 1)


def analyse(board, move=None):
    """(best move, its score, its line, your move's score or None). Scores are for the side to move."""
    import chess.engine
    path = engine_path()
    if not path:
        raise FileNotFoundError("Stockfish is not downloaded yet. Run .\\run.ps1 -Mode chess-setup")
    more = {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    engine = chess.engine.SimpleEngine.popen_uci(path, **more)
    try:
        engine.configure({"Threads": min(2, max(1, (os.cpu_count() or 2) // 2)), "Hash": 64})
        limit = chess.engine.Limit(time=SECONDS)
        best = engine.analyse(board, limit)
        yours = engine.analyse(board, limit, root_moves=[move])["score"].pov(board.turn) if move and move != best["pv"][0] else None
        score = best["score"].pov(board.turn)
        return best["pv"][0], score, best["pv"], score if move == best["pv"][0] else yours
    finally:
        engine.quit()


def reason(board, move) -> str:
    """WHY: asked "why?", he had only the verdict to repeat. What the moved piece does is on the board."""
    import chess
    after = board.copy()
    piece = NAMES[board.piece_type_at(move.from_square)]
    after.push(move)
    covered = ", ".join(chess.square_name(s) for s in after.attacks(move.to_square))
    return f"If asked why, say what the move does: the {piece} on {chess.square_name(move.to_square)} then covers {covered or 'no square'}."


def facts(board, said: str = ""):
    """(text for the model, the best move as words). ValueError when `said` is no move here."""
    import chess
    move = None
    if said:
        for _ in range(3):  # you may name the move you have just played, before or after the reply
            move = parse_move(said, board)
            if move or not board.move_stack:
                break
            board.pop()
        if move is None:
            raise ValueError(f"{said!r} is not a legal move on this board")
    best, score, line, yours = analyse(board, move)
    walk, after = board.copy(), []
    for step in line[:5]:
        after.append(walk.san(step))
        walk.push(step)
    side = "White" if board.turn == chess.WHITE else "Black"
    out = [f"{side} to move. {position(board)}",
           f"Stockfish's best move for {side}: {speak(board, best)}, {pawns(score)}. Its line: {' '.join(after)}."]
    if move is not None:
        loss = max(0.0, chance(score) - chance(yours))
        word = ("the best move" if move == best else "about as good as the best" if loss < 5 else
                "an inaccuracy" if loss < 10 else "a mistake" if loss < 15 else "a blunder")
        out.append(f"The move asked about, {speak(board, move)}, is {word}: {pawns(yours)}.")
        out.append(reason(board, move))
    return " ".join(out), speak(board, best)
