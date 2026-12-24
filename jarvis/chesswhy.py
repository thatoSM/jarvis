"""The answer to "why?" and to anything you say back about a verdict. It reads YOUR words for the move, piece, square or
claim you mean, checks it on the board (Stockfish for what happens next), and says whether you are right.

No model is used anywhere here: every word comes from the board or from Stockfish."""
import re

import chess

from . import chesscoach as coach
from . import chesstalk

_WORD = r"(?:knight|bishop|rook|queen|king|pawn)"
_TYPES = {name: value for value, name in coach.NAMES.items()}
# the order matters: "not defended" must be read before "defended"
_CLAIMS = (
    ("undefended", r"\b(?:not|isn'?t|is not|aren'?t|are not)\s+(?:\w+\s+){0,2}(?:defended|protected|safe)\b|\bundefended\b|\bunprotected\b|"
                   r"\bhanging\b|\bfor free\b|\bis free\b|\b(?:nothing|nobody|no one) (?:defends|protects)\b|\bno defender"),
    ("blocked", r"\bblock\w*\b|\bstuck\b|\btrapped\b|\bshut\b|\b(?:can'?t|cannot) (?:move|get out)\b|\bno squares?\b"),
    ("defended", r"\b(?:defend\w*|protect\w*|guard\w*)\b|\bis safe\b"),
    ("attacked", r"\battack\w*\b|\bthreat\w*\b|\bin danger\b|\b(?:can|will|could) (?:just )?(?:take|capture)\b|\blos(?:e|ing) (?:my|the)\b"),
    ("better", r"\bbetter\b|\bstronger\b|\bas good\b"),
)
_TIMES = {"once": 1, "twice": 2, "two times": 2, "three times": 3, "thrice": 3, "four times": 4}
_MOVE_PHRASE = re.compile(
    rf"\b{_WORD}(?:\s+on\s+(?:the\s+)?[a-h][1-8]?)?\s+(?:on\s+)?(?:to|takes|captures?)\s+(?:the\s+)?(?:(?:{_WORD}|on)\s+){{0,2}}[a-h][1-8]\b|"
    rf"\bcastl\w*(?:\s+(?:king|queen)[\s-]?side)?|\b(?:takes|taking|play|playing|about|not)\s+(?:on\s+)?[a-h][1-8]\b|\b[nbrqk]x?[a-h][1-8]\b")
_NOUN = re.compile(rf"\b(?:([a-h][1-8])[\s-]+({_WORD})|([a-h])[\s-]+({_WORD})|({_WORD})(?:\s+(?:on|at)\s+(?:the\s+)?([a-h])([1-8])?\b)?)s?\b")


def claim(said: str) -> str:
    """What you say is true about the board: "defended", "blocked" and so on. "" when you only ask."""
    t = chesstalk.normalise(said)
    return next((kind for kind, pattern in _CLAIMS if re.search(pattern, t)), "")


def disputes(said: str) -> bool:
    """"No, that's wrong"."""
    return bool(re.search(r"\b(?:you(?:'re| are)|that(?:'s| is)|it(?:'s| is)) (?:wrong|not true|not right|not correct)\b", chesstalk.normalise(said)))


def count(squares: int) -> str:
    return {1: "once", 2: "twice", 3: "three times"}.get(squares, f"{squares} times")


def listed(items) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def after(board, move):
    pos = board.copy()
    pos.push(move)
    return pos


def noun(pos, square, you) -> str:
    """"your pawn on d4" / "the knight on f6"."""
    return f"{'your' if pos.color_at(square) == you else 'the'} {coach.NAMES[pos.piece_type_at(square)]} on {chess.square_name(square)}"


def defenders(pos, square) -> list:
    """The pieces that could really take back there: a pinned one cannot, and a king cannot into a second attacker."""
    colour = pos.color_at(square)
    found = [s for s in pos.attackers(colour, square) if not (pos.is_pinned(colour, s) and square not in pos.pin(colour, s))]
    if len(pos.attackers(not colour, square)) > 1:
        found = [s for s in found if pos.piece_type_at(s) != chess.KING]
    return sorted(found, key=lambda s: coach.VALUE[pos.piece_type_at(s)] or 99)


def captures(pos, square) -> list:
    """Legal captures of that square, cheapest attacker first."""
    found = [m for m in pos.legal_moves if m.to_square == square and pos.is_capture(m)]
    return sorted(found, key=lambda m: coach.VALUE[pos.piece_type_at(m.from_square)] or 99)


def exchange(pos, square) -> int:
    """Material the side to move wins by taking on that square and playing the swaps out. 0 = not worth taking."""
    found = captures(pos, square)
    if not found:
        return 0
    taken = coach.VALUE[pos.piece_type_at(square) or chess.PAWN]
    pos.push(found[0])
    won = max(0, taken - exchange(pos, square))
    pos.pop()
    return won


def passed(board):
    """The same position with the other side to move, or None while in check."""
    if board.is_check():
        return None
    pos = board.copy()
    pos.push(chess.Move.null())
    return pos


def loose(board, move) -> list:
    """Your pieces that this move leaves to be won, the biggest first."""
    pos, you, found = after(board, move), board.turn, []
    taken = coach.VALUE[board.piece_type_at(move.to_square) or chess.PAWN] if board.is_capture(move) else 0
    earlier = passed(board)
    for square in chess.SquareSet(pos.occupied_co[you] & ~pos.kings):
        won = exchange(pos, square) - (taken if square == move.to_square else 0)
        if won > 0 and not (square != move.to_square and earlier and exchange(earlier, square) > 0):
            found.append((won, square))
    return [square for _, square in sorted(found, reverse=True)]


def amount(points: int) -> str:
    words = {1: "a pawn", 2: "two pawns", 3: "a piece", 4: "four pawns' worth", 5: "a rook", 9: "a queen"}
    return words.get(points, f"{points} pawns' worth")


def balance(pos, you) -> int:
    """Your material once everything worth taking has been taken."""
    value = coach.settled(pos)
    return value if pos.turn == you else -value


def _best(pos):
    """Stockfish's answer in this position."""
    import chess.engine
    with coach._lock:
        return coach.engine().analyse(pos, chess.engine.Limit(time=coach.QUICK))["pv"][0]


def hanging(board, move, square) -> str:
    """A piece this move leaves to be taken: who defends it, or Stockfish plays the capture and we see what follows."""
    pos, you = after(board, move), board.turn
    take = captures(pos, square)[0]
    taking = coach.speak(pos, take).split(",")[0]
    guards = defenders(pos, square)
    name = noun(pos, square, you).capitalize()
    if guards:
        return (f"{name} is defended by {listed([noun(pos, s, you) for s in guards])}, "
                f"but {taking} by their {coach.NAMES[pos.piece_type_at(take.from_square)]} still wins material.")
    then = after(pos, take)
    answer = None if then.is_game_over() else _best(then)
    if answer is None:
        return f"{name} has no defender: they play {taking} and the game is over."
    last = after(then, answer)
    change = balance(last, you) - coach.material(board, you)
    result = f"end up {amount(-change)} down" if change < 0 else "get the material back" if change == 0 else f"come out {amount(change)} ahead"
    return f"{name} has no defender: they play {taking}, you reply {coach.speak(then, answer).split(',')[0]} and {result}."


def _name(board, move) -> str:
    return coach.speak(board, move).split(",")[0].capitalize()  # "check" and "mate" are said once, by purpose()


def _outcome(board, line) -> str:
    """What the material is after Stockfish's line."""
    pos, you = board.copy(), board.turn
    for index, move in enumerate(line):
        if index >= 6 and not pos.is_capture(move):
            break
        pos.push(move)
    change = balance(pos, you) - coach.material(board, you)
    return f"you come out {amount(change)} ahead" if change > 0 else f"you end up {amount(-change)} down" if change < 0 else "material stays level"


def refutation(board, move, line) -> str:
    """Why a move is worse: a piece it leaves, else their best answer to it."""
    left = loose(board, move)
    if left:
        return hanging(board, move, left[0])
    wrong = coach.drawback(board, move)
    if wrong:
        return f"{_name(board, move)} {wrong}."
    if len(line) > 1:
        return f"After {_name(board, move).lower()} they play {coach.speak(after(board, move), line[1])}, and {_outcome(board, line)}."
    return f"{_name(board, move)} {coach.purpose(board, move)}."


def best_sentence(board, best) -> str:
    text = f"{_name(board, best)} is stronger: it {coach.purpose(board, best)}."
    left = loose(board, best)
    if left and not board.is_capture(best):
        text = f"{_name(board, best)} is stronger: it {coach.purpose(board, best)}, and after their captures {_outcome(board, _line_for(best))}."
    return text


def _line_for(move):
    line = coach._last.get("best")
    return line if line and line[0] == move else [move]


# ---------- which move, piece and square you mean ----------
def named_move(said: str, board):
    """(move, phrase) for the move in your words. (None, phrase) = you named one that is not legal; (None, "") = none."""
    t = chesstalk.normalise(said)
    for found in _MOVE_PHRASE.finditer(t):
        phrase = re.sub(r"^(?:play|playing|about|not|taking)\s+", "takes " if found[0].startswith("taking") else "", found[0])
        phrase = re.sub(rf"\b(?:to|takes|captures?) (?:the )?(?:{_WORD} )on ", "takes ", phrase)
        moves = coach.parse_move(phrase, board)
        if len(moves) == 1:
            return moves[0], phrase
        return None, "" if moves else found[0]
    return None, ""


def nouns(said: str, skip: str = "") -> list:
    """[(piece type, square or None, file or None)] for the pieces you name."""
    t = chesstalk.normalise(said)
    if skip:
        t = t.replace(skip, " ")
    found = []
    for m in _NOUN.finditer(t):
        square, kind1, file, kind2, kind3, on_file, on_rank = m.groups()
        if on_rank:
            square = on_file + on_rank
        found.append((_TYPES[kind1 or kind2 or kind3], chess.parse_square(square) if square else None, file or (None if on_rank else on_file)))
    return found


def locate(wanted, positions, about, you, prefer=(), whose=None):
    """(position, square) of the piece you mean. Order: the square you said, the squares the coach just talked about,
    the squares that matter to the move, then the only or the most attacked one."""
    kind, square, file = wanted

    def fits(pos, s):
        return pos.piece_type_at(s) == kind and (file is None or chess.square_name(s)[0] == file) and whose in (None, pos.color_at(s))
    if square is not None:
        return next(((pos, square) for pos in positions if pos.piece_type_at(square) == kind), (None, square))
    for s in [*[chess.parse_square(n) for n in re.findall(r"[a-h][1-8]", about)], *prefer]:
        for pos in positions:
            if fits(pos, s):
                return pos, s
    for pos in positions:
        found = [s for s in chess.SquareSet(pos.occupied) if fits(pos, s)]
        if found:
            found.sort(key=lambda s: (pos.color_at(s) != you if kind == chess.BISHOP else False, -len(pos.attackers(not pos.color_at(s), s)), abs(chess.square_file(s) - 3.5), pos.color_at(s) != you))
            return pos, found[0]
    return None, None


# ---------- the answers ----------
def _moves_to(pos, square) -> list:
    return [s for s in pos.attacks(square) if pos.color_at(s) != pos.color_at(square)]


def blocked(pos, square, you, move, board) -> str:
    free, piece = _moves_to(pos, square), noun(pos, square, you)
    cause = f"after {_name(board, move).lower()}, " if move is not None and pos.fen() != board.fen() else ""
    if pos.piece_type_at(square) == chess.PAWN:
        step = square + (8 if pos.color_at(square) == chess.WHITE else -8)
        if pos.piece_at(step):
            return f"You're right: {piece} is blocked by {noun(pos, step, you)}."
        return f"No: {piece} can still move to {chess.square_name(step)}."
    own = [s for s in pos.attacks(square) if pos.color_at(s) == pos.color_at(square)]
    if not free:
        return f"You're right: {cause}{piece} has no square, because of {listed([noun(pos, s, you) for s in own[:3]])}."
    before = set(_moves_to(board, square)) if board.piece_at(square) == pos.piece_at(square) else set()
    lost = sorted(before - set(free), key=lambda s: -abs(chess.square_distance(square, s)))
    can = listed([chess.square_name(s) for s in free[:3]])
    if lost and cause:
        return f"Partly right: {cause}{piece} loses the way to {chess.square_name(lost[0])}, but it can still go to {can}."
    return f"No: {cause}{piece} is not shut in, it can go to {can}."


def guarded(pos, square, you, kind, said) -> str:
    """"It is defended" / "it is not": counted on the board."""
    guards, piece = defenders(pos, square), noun(pos, square, you)
    by = listed([noun(pos, s, you) for s in guards]) if guards else ""
    if kind == "undefended":
        return f"No: {piece} is defended by {by}." if guards else f"You're right: nothing defends {piece}."
    times = next((n for words, n in _TIMES.items() if re.search(rf"\b{words}\b", said.lower())), None)
    if not guards:
        return f"No: nothing defends {piece}."
    if times is not None and times != len(guards):
        return f"No: {piece} is defended {count(len(guards))}, by {by}."
    return f"You're right: {piece} is defended {count(len(guards))}, by {by}."


def attacked(pos, square, you) -> str:
    colour = pos.color_at(square)
    by = [s for s in pos.attackers(not colour, square)]
    piece = noun(pos, square, you)
    if not by:
        return f"No: nothing attacks {piece}."
    turn = pos.copy()
    if turn.turn == colour:
        turn = passed(pos) or turn
    worth = exchange(turn, square) > 0
    guards = defenders(pos, square)
    tail = "taking it wins material" if worth else f"it is defended by {listed([noun(pos, s, you) for s in guards])}, so taking it gains nothing"
    return f"You're right: {listed([noun(pos, s, you) for s in by])} {'attack' if len(by) > 1 else 'attacks'} {piece}, and {tail}."


def relation(subject, target, positions, about, you, kind) -> str:
    """"The bishop attacks the knight": does it?"""
    pos, first = locate(subject, positions, about, you)
    if pos is None:
        return ""
    hits = [s for s in pos.attacks(first) if pos.piece_type_at(s) == target[0]
            and (pos.color_at(s) == pos.color_at(first)) == (kind == "defended")
            and (target[1] in (None, s)) and (target[2] is None or chess.square_name(s)[0] == target[2])]
    verb = "defends" if kind == "defended" else "attacks"
    if hits:
        return f"You're right: {noun(pos, first, you)} {verb} {noun(pos, hits[0], you)}."
    return f"No: {noun(pos, first, you)} does not {verb[:-1]} a {coach.NAMES[target[0]]} there."


def judged_move(board, move, best, score_for) -> tuple:
    """(is it as good as the best, its line)."""
    score, line, best_score = score_for(board, move)
    return move == best or coach.tied(best_score, score) or (not score.is_mate() and not best_score.is_mate() and score.score() >= best_score.score()), line


def position_answer(said, board, about) -> str:
    """A claim about the position in front, with no verdict to talk about."""
    kind, wanted = claim(said), nouns(said)
    if not kind or not wanted:
        return ""
    pos, square = locate(wanted[-1] if kind != "blocked" else wanted[0], [board], about, board.turn)
    if pos is None or pos.piece_at(square) is None:
        return "No: there is no piece like that on the board."
    you = board.turn
    return (blocked(pos, square, you, None, board) if kind == "blocked" else attacked(pos, square, you) if kind == "attacked"
            else guarded(pos, square, you, kind, said) if kind in ("defended", "undefended") else "")


# ---------- several claims in one sentence ----------
_CLAUSE = re.compile(r"[.!?;,]+|\b(?:but|while|and|then|so|because)\b")
_TARGET = rf"(?:(?:the|my|that|this|a|your|their) )?({_WORD}|it)\b(?:\s+on\s+(?:the\s+)?([a-h][1-8]))?"
_CAN_TAKE = re.compile(rf"\b(?:their|his|her|the) ({_WORD}) (?:can|could|will|is able to) (?:just )?(?:take|capture)s?(?: back)?\b(.*)")
_IF_TAKE = re.compile(rf"\bif i (?:take|capture)s?\b(?:\s+(?:the|their) {_WORD})?(?:\s+on)?\s+([a-h][1-8])\b")
_LOSE = re.compile(rf"\b(?:lose|losing|loses) {_TARGET}")
_UNDEFENDED = re.compile(rf"\b({_WORD}|it)\b(?:\s+on\s+(?:the\s+)?([a-h][1-8]))?(?:\s+(?:is|stays|gets|left))?\s+"
                         r"(?:undefended|unprotected|hanging|(?:not|isn'?t) (?:defended|protected))\b")
_DEFENDS = re.compile(rf"\b(?:defend|protect|guard)(?:s|ing)? {_TARGET}")


def _claims_in(said: str, board) -> list:
    """[(kind, piece word, square, extra)] for each thing you claim, plus the move you talk about."""
    found, move, last = [], None, None
    for clause in _CLAUSE.split(chesstalk.normalise(said)):
        if not _IF_TAKE.search(clause):
            named, _ = named_move(clause, board)
            move = named or move
        taking = _CAN_TAKE.search(clause)
        if taking:
            condition = _IF_TAKE.search(clause)
            target = re.search(_TARGET, _IF_TAKE.sub("", taking[2]))
            if condition:
                found.append(("retake", taking[1], condition[1], None))
            else:
                word, square = target.groups() if target else ("it", None)
                if word == "it" and last:
                    word, square = last
                found.append(("take", word, square, taking[1]))
                last = word, square
            continue
        for kind, pattern in (("lose", _LOSE), ("undefended", _UNDEFENDED), ("defends", _DEFENDS)):
            hit = pattern.search(clause)
            if hit:
                word, square = hit.groups()
                if word == "it" and last:
                    word, square = last
                found.append((kind, word, square, None))
                last = word, square
                break
    return [(c, move) for c in found]


def _which(kind, word, square, pos, you, mover):
    """(square, "") of the piece you mean, or (None, the question to ask you)."""
    if word == "it":
        return None, "Which piece do you mean?"
    piece = _TYPES[word]
    mine = list(pos.pieces(piece, you))
    if square is not None:
        square = chess.parse_square(square)
        if pos.piece_type_at(square) == piece:
            return square, ""
    elif len(mine) != 1:  # the one your words fit: defended by the piece you moved, or one they can take
        fitting = [s for s in mine if (mover in pos.attackers(you, s) if kind == "defends" else pos.attackers(not you, s))]
        if len(fitting) == 1:
            return fitting[0], ""
    else:
        return mine[0], ""
    if not mine:
        return None, f"You have no {word} there. Which piece do you mean?"
    if kind == "defends" and square is not None:
        mine = [s for s in mine if mover in pos.attackers(you, s)] or mine
    choices = " or ".join(f"the one on {chess.square_name(s)}" for s in mine[:3])
    if square is None:
        return None, f"Which {word} do you mean, {choices}?"
    there = f"There is no {word} on {chess.square_name(square)}."
    return None, f"{there} Do you mean your {word} on {chess.square_name(mine[0])}?" if len(mine) == 1 else f"{there} Do you mean {choices}?"


def several(said: str, board, mine) -> str:
    """Two claims or more: each is checked by itself, the threat answered first. "" for a single claim."""
    claims = _claims_in(said, board)
    if len(claims) < 2:
        return ""
    you = board.turn
    threats, later, support, asks, done = [], [], [], [], set()
    # threats before "it is undefended": both are often about the same piece, and the threat says more
    for (kind, word, square, attacker), move in sorted(claims, key=lambda c: ("take", "lose", "retake", "undefended", "defends").index(c[0][0])):
        move = move or mine
        pos = after(board, move)
        if kind == "retake":
            target = chess.parse_square(square)
            takes = [m for m in captures(board, target)]
            if not takes:
                asks.append(f"You cannot take on {square}. Which capture do you mean?")
                continue
            then = after(board, takes[0])
            back = [m for m in captures(then, target) if then.piece_type_at(m.from_square) == _TYPES[word]]
            if back:
                later.append(f"Yes: after {coach.speak(board, takes[0]).split(',')[0]}, their {word} can take back on {square}.")
            else:
                later.append(f"No: after {coach.speak(board, takes[0]).split(',')[0]}, their {word} cannot take back on {square}.")
            continue
        target, question = _which(kind, word, square, pos, you, move.to_square)
        if target is None:
            asks.append(question)
            continue
        piece, guards = noun(pos, target, you), defenders(pos, target)
        held = f"{listed([noun(pos, s, you) for s in guards])} can take back" if guards else "nothing defends it"
        if kind == "defends":
            verb = f"{_name(board, move).lower()} defends" if move.to_square in pos.attackers(you, target) else ""
            support.append(f"You're right: {verb} {piece}." if verb else f"No: {_name(board, move).lower()} does not defend {piece}.")
            continue
        if target in done:
            continue
        done.add(target)
        takes = captures(pos, target)
        if kind == "take":
            by = [m for m in takes if pos.piece_type_at(m.from_square) == _TYPES[attacker]]
            threats.append(f"Yes: their {attacker} can take {piece}, and {held}." if by else f"No: their {attacker} cannot take {piece}.")
        elif kind == "lose":
            if takes and exchange(pos, target) > 0:
                by = coach.NAMES[pos.piece_type_at(takes[0].from_square)]
                threats.append(f"Yes, you can lose {piece}: their {by} can take it, and {held}.")
            else:
                threats.append(f"No: you do not lose {piece}, {held}.")
        else:
            threats.append(f"No: {piece} is defended by {listed([noun(pos, s, you) for s in guards])}." if guards
                           else f"You're right: nothing defends {piece}.")
    # WHY this order: what can cost you material comes first, the rest after it
    answers = threats + later + support
    return " ".join(dict.fromkeys(answers + asks))


def explain(said, board, mine_line, best_line, scores, label, about, second=None) -> str:
    """One or two short sentences about exactly what you said."""
    found = several(said, board, mine_line[0])
    if found:
        return found
    mine, best = mine_line[0], best_line[0]
    you, t = board.turn, chesstalk.normalise(said)
    kind = claim(said)
    move, phrase = named_move(said, board)
    same = mine == best or coach.tied(scores[1], scores[0])
    wanted = nouns(said, phrase)
    mine_pos, best_pos = after(board, mine), after(board, best)

    if move is None and phrase:
        return f"No: {phrase} is not a legal move here. {best_sentence(board, best) if not same else ''}".strip()

    # you say another move is better, or ask why not that one
    if move is not None and move not in (mine,) and kind in ("better", "", "attacked"):
        good, line = judged_move(board, move, best, coach.score_for)
        if kind == "better" or re.search(r"\bwhy not\b|\b(?:what|how) about\b|\binstead\b|\bbetter\b", t):
            if move == best:
                return f"You're right: {_name(board, move).lower()} is the best move here. It {coach.purpose(board, move)}."
            if good:
                return f"You're right: {_name(board, move).lower()} is just as good as {_name(board, best).lower()}."
            return f"No. {refutation(board, move, line)} {best_sentence(board, best) if move != best else ''}".strip()
    if kind == "better" and move is None:
        if same:
            return f"No: nothing here is better than {_name(board, mine).lower()}. It {coach.purpose(board, mine)}."
        return f"You're right. {best_sentence(board, best)}"

    if kind and wanted:
        found = _claimed(said, kind, move, wanted, board, mine, best, about, same)
        if found:
            return found
    if kind in ("defended", "undefended", "blocked", "attacked") and not wanted:
        # "that's already defended": the piece the coach was just talking about
        square = _spoken_of(about, [board, mine_pos, best_pos])
        if square:
            pos, s = square
            return (blocked(pos, s, you, mine, board) if kind == "blocked" else attacked(pos, s, you) if kind == "attacked"
                    else guarded(pos, s, you, kind, said))

    if re.search(r"\bbrilliant\b", t) and label == "brilliant":
        return _sacrifice(board, mine_line)
    if re.search(r"\b(?:great|only (?:good )?move)\b", t) and label == "great" and second is not None:
        return f"{_name(board, mine)} {coach.purpose(board, mine)}. The next best, {_name(board, second).lower()}, is much weaker."
    wrong = why_verdict(board, mine_line, best_line, same, label)
    if disputes(said):
        return "I checked the board again. " + wrong
    return wrong


def _spoken_of(about, positions):
    for name in reversed(re.findall(r"[a-h][1-8]", about)):
        for pos in positions:
            if pos.piece_at(chess.parse_square(name)):
                return pos, chess.parse_square(name)
    return None


def _claimed(said, kind, move, wanted, board, mine, best, about, same) -> str:
    you = board.turn
    moved = move if move is not None else mine
    moved_pos = after(board, moved)
    positions = [board, after(board, mine), after(board, best)]

    if kind in ("defended", "attacked") and move is not None:
        # "bishop to e3 also defends the pawn": which pawn that square looks at, and was it defended without the move
        hits = [s for s in moved_pos.attacks(move.to_square) if moved_pos.piece_type_at(s) == wanted[-1][0]]
        if not hits:
            return f"No: from {chess.square_name(move.to_square)} it does not reach a {coach.NAMES[wanted[-1][0]]}."
        hits.sort(key=lambda s: (-len(moved_pos.attackers(not moved_pos.color_at(s), s)), abs(chess.square_file(s) - 3.5)))
        square = hits[0]
        if moved_pos.color_at(square) != you:
            return f"You're right: {_name(board, move).lower()} attacks {noun(moved_pos, square, you)}."
        guards = [s for s in defenders(board, square) if s != move.from_square] if board.piece_at(square) else []
        if re.search(r"\balready\b", said, re.I) or re.search(r"\bwhy\b", said, re.I):
            if not guards:
                return f"No: without that move nothing defends {noun(moved_pos, square, you)}."
            need = "" if board.attackers(not you, square) else ", and nothing attacks it"
            text = f"You're right: {noun(board, square, you)} is already defended by {listed([noun(board, s, you) for s in guards])}{need}."
            return text if same or move == best else f"{text} {best_sentence(board, best)}"
        return f"You're right: {_name(board, move).lower()} defends {noun(moved_pos, square, you)}."

    if kind in ("defended", "attacked") and len(wanted) > 1 and re.search(rf"\b{_WORD}\b.*\b(?:defends|protects|attacks|threatens)\b.*\b{_WORD}\b",
                                                                        chesstalk.normalise(said)):
        found = relation(wanted[0], wanted[1], positions[1:] + positions[:1], about, you, kind)
        if found:
            return found

    if kind == "blocked":
        # the bishop may have moved in your move: then you mean it where the better move leaves it
        for pos, played in ((positions[1], mine), (positions[2], best), (board, None)):
            _, square = locate(wanted[0], [pos], "", you)
            if square is not None and pos.piece_type_at(square) == wanted[0][0] and pos.color_at(square) == you:
                return blocked(pos, square, you, played, board)
        return "No: there is no piece like that of yours to block."

    subject = wanted[-1]
    words = chesstalk.normalise(said)
    whose = you if re.search(r"\b(?:my|your)\b", words) else (not you) if re.search(r"\b(?:their|his|her)\b", words) else None
    # "my queen" is where your move puts it
    order = positions if kind in ("defended", "undefended") and whose != you else [positions[1], positions[0], positions[2]]
    taken = [m.to_square for m in (best, mine) if board.is_capture(m)]
    pos, square = locate(subject, order, about, you, prefer=taken, whose=whose)
    if pos is None or pos.piece_at(square) is None:
        where = f" on {chess.square_name(square)}" if square is not None else ""
        return f"No: there is no {coach.NAMES[subject[0]]}{where} there."
    if kind == "attacked":
        return attacked(pos, square, you)
    if kind not in ("defended", "undefended"):
        return ""
    text = guarded(pos, square, you, kind, said)
    # you were right about their piece: show why the capture is still the move
    if square == best.to_square and board.is_capture(best) and pos.color_at(square) != you and text.startswith("You're right"):
        text += f" {_name(board, best)} is still best: after the swaps {_outcome(board, coach._last['best'])}."
    return text


def _sacrifice(board, line) -> str:
    move = line[0]
    pos = after(board, move)
    given = loose(board, move)
    what = f"You give up {noun(pos, given[0], board.turn)}" if given else "You give up material"
    then = f", and after their best reply {coach.speak(pos, line[1]).split(',')[0]} you still stand well" if len(line) > 1 else ""
    return f"{what}{then}. It {coach.purpose(board, move)}."


def why_verdict(board, mine_line, best_line, same, label) -> str:
    """Plain "why?": what is wrong or right with your move, and what the better one does."""
    mine, best = mine_line[0], best_line[0]
    left = loose(board, mine)
    if not same:
        small = label in ("good", "inaccuracy") and not left and not coach.drawback(board, mine)
        # when both moves "do" the same thing, that explains nothing: show their answer instead
        first = f"{_name(board, mine)} {coach.purpose(board, mine)}." if small and coach.purpose(board, mine) != coach.purpose(board, best) \
            else refutation(board, mine, mine_line)
        return f"{first} {best_sentence(board, best)}"
    text = f"{_name(board, mine)} {coach.purpose(board, mine)}"
    if label == "brilliant":
        return _sacrifice(board, mine_line)
    if left:
        return f"{text}. {hanging(board, mine, left[0])}"
    wrong = coach.drawback(board, mine)
    if wrong:
        return f"{text} but {wrong}."
    if len(mine_line) > 1:
        return f"{text}. Expect {coach.speak(after(board, mine), mine_line[1])} in reply."
    return f"{text}."
