"""The tab title your Spar page writes (chess-coach, spTitle), built here the same way. The Windows job checks the real page."""
import re

import chess


def spar_title(moves="", start=None, over=False, browser=" - Google Chrome") -> str:
    """`moves` is a move list as text ("1. e4 e5 2. Nf3") or a list of moves."""
    if isinstance(moves, str):
        moves = re.sub(r"\d+\.(\.\.)?", " ", moves).split()
    board = chess.Board(start) if start else chess.Board()
    fens, ucis, last = [board.fen()], [], "-"
    for san in moves:
        move = board.parse_san(san) if isinstance(san, str) else san
        last = board.san(move)
        ucis.append(move.uci())
        board.push(move)
        fens.append(board.fen())
    ply = len(ucis)
    back = max(0, ply - 2)
    return (f"Repertoire drill; SPAR; ply={ply}; last={last}; state={'over' if over else 'play'}; fen={fens[-1]}; "
            f"base={fens[back]}; moves={','.join(ucis[back:]) or '-'}; END{browser}")
