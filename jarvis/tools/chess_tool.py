"""The chess tool: the model hears the move in any wording, Stockfish judges it, the model tells you in its own words."""
from .. import chesscoach, features
from .. import result as res


def chess_coach(move: str = "") -> str:
    """Read the chess board on the screen and get Stockfish's facts about it. Call this for ANY talk about a chess game on the
    screen: a move the user played, plans or asks about, "why?", "was that good?", a hint, or a claim about a piece. You cannot
    judge chess yourself, so call it again for every new move. Then answer in your own words, short, from these facts only.
    For a hint, give an idea and not the move, unless they ask for the move.

    Args:
        move: The user's move, as notation or plain words: "Nf3", "h2", "rook to h2", "bishop takes f7", "castle king side".
            Give the piece only if they said it. For "why?" repeat the move being discussed. Empty = the position and its best move.
    """
    if not features.on("chess"):
        return res.failed("The chess coach is switched off. The user can say: turn on chess coach.", "off", say="The chess coach is off. Say: turn on chess coach.")
    return chesscoach.answer(move)
