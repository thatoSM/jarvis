"""The chess tool: the model hears the move in any wording, Stockfish judges it, the model tells you in its own words."""
from .. import chesscoach, features
from .. import result as res


def chess_coach(move: str = "") -> str:
    """Stockfish's facts about the chess board on the screen. Call it for ANY talk about that game: a move played, planned or asked
    about, "why?", a hint, a claim about a piece. You cannot judge chess yourself, so call it again for every move, then answer short,
    in your own words, from these facts only. A hint is an idea, not the move.

    Args:
        move: The user's move in notation or plain words, with the piece only if they named it. For "why?" the move being discussed. Empty = the position and its best move.
    """
    if not features.on("chess"):
        return res.failed("The chess coach is switched off. The user can say: turn on chess coach.", "off", say="The chess coach is off. Say: turn on chess coach.")
    return chesscoach.answer(move)
