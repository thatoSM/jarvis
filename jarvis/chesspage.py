"""Reads a chess page as text: which site and kind of game it is, and the board on it.

Engine help is allowed here ONLY on your Spar page, on Lichess or Chess.com against their computer, and on their analysis
boards. A person, a BOT account or anything unclear is refused. This is fixed in code on purpose: there is no setting."""
import re

# what the browser adds after the page's own title
_BROWSER_END = re.compile(r"(?: and \d+ more pages?)?(?:\s+-\s+(?:personal|work|profile \d+))?\s+-\s+(?:google chrome|microsoft edge|brave)$", re.I)
# WHY whole-title matches: a user name has no spaces, so no person can be called "Stockfish level 3" or "the Computer"
_LICHESS_AI = re.compile(r"(?:your turn - )?(?:play )?stockfish level ([1-8])\s*[•·|-]\s*lichess\.org", re.I)
_LICHESS_BOARD = re.compile(r"analysis board\s*[•·|-]\s*lichess\.org", re.I)
_CHESSCOM_AI = re.compile(r"play (?:chess )?(?:online )?(?:against|vs\.?) (?:the )?computer\s*[-|]\s*chess\.com", re.I)
_CHESSCOM_BOARD = re.compile(r"(?:chess )?analysis(?: board(?: and pgn editor)?)?\s*[-|]\s*chess\.com", re.I)
_CHESS_SITE = re.compile(r"lichess|chess\.com", re.I)
_BOT = re.compile(r"(?:^|\n)\s*BOT(?:\s|\n)")
_PERSON_ONLY = re.compile(r"offer draw|send a message|\babort\b", re.I)  # buttons a computer game does not have
_VARIANT = re.compile(r"\b(?:chess960|crazyhouse|atomic|antichess|horde|racing kings|three-check|king of the hill)\b", re.I)
_OVER = re.compile(r"(?<![\w.])(?:1-0|0-1|½-½)(?![\w.])|is victorious|game aborted|\bstalemate\b", re.I)
_FEN = re.compile(r"(?<![\w/])((?:[pnbrqkPNBRQK1-8]+/){7}[pnbrqkPNBRQK1-8]+ [wb] (?:-|[KQkq]{1,4}) (?:-|[a-h][36]) \d+ \d+)(?![\w/])")
_SAN = r"(?:O-O(?:-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)[+#]?"
_SKIP = re.compile(r"[?!]+|[+-]?\d+\.\d+|#-?\d+|[±∓⩲⩱∞=+−]+|\d+(?:\.\d+)?s|\d+:\d+(?:\.\d+)?|\(book|ends\)")
_FIGURINES = str.maketrans("♔♕♖♗♘♚♛♜♝♞", "KQRBNKQRBN")
_PAWNS = str.maketrans("", "", "♙♟")

PERSON = "That game is against a person, so I give no analysis, hints or labels."
BOT = "That opponent is a BOT account, where engine help is not allowed, so I give no analysis, hints or labels."
UNCLEAR = "I cannot tell that this is a computer game or an analysis board, so I give no analysis, hints or labels."


CHESS_PICTURE = "I do not judge chess from a picture of the screen. Turn on the chess coach and ask it."


# a page about chess is not a board: a video or a search result is never one
_ABOUT = re.compile(r"(?:-\s*(?:youtube|google search|search|twitch|tiktok)|\bat duckduckgo)$", re.I)
_BOARD_TITLE = re.compile(r"chess\.com|lichess|stockfish|repertoire drill|\bchess (?:spar|drill)\b|\bspar\b.*\bchess\b", re.I)


def chess_title(title: str) -> bool:
    """True only for a real board page: Lichess, Chess.com, Stockfish, or your drill / Spar page."""
    name = page_title(title)
    return not _ABOUT.search(name) and bool(_BOARD_TITLE.search(name))


def picture_refusal(title: str) -> str:
    """Why nothing may be read off the screen for this window: "" when it is not a chess window."""
    if not chess_title(title):
        return ""
    return why_blocked(title, "") if kind(title) == "blocked" else CHESS_PICTURE


def without_moves(text: str) -> str:
    """A screen list with the move notation and positions blanked: a model never gets a board to advise on."""
    text = _FEN.sub("[chess position]", text or "")
    return re.sub(rf"(?<![\w,.]){_SAN}(?![\w,])", "[move]", text)


class Unclear(Exception):
    """The board cannot be trusted, or help is not allowed here; the message says why."""


class Refused(Unclear):
    """Not allowed here. The message is the whole sentence to say."""


class Position:
    def __init__(self, board, sans, over=False):
        self.board, self.sans, self.over = board, sans, over


def page_title(title: str) -> str:
    return _BROWSER_END.sub("", " ".join((title or "").replace("\u200b", "").split()))


def kind(title: str) -> str:
    """"lichess-ai", "lichess-board", "chesscom-ai", "chesscom-board", "blocked" (another chess-site page) or "other"."""
    name = page_title(title)
    for found, pattern in (("lichess-ai", _LICHESS_AI), ("lichess-board", _LICHESS_BOARD),
                           ("chesscom-ai", _CHESSCOM_AI), ("chesscom-board", _CHESSCOM_BOARD)):
        if pattern.fullmatch(name):
            return found
    return "blocked" if _CHESS_SITE.search(name) and not _ABOUT.search(name) else "other"


PERSON_PAGE = ("That chess page may be a game against a person, so I will not click, press or type anything there, "
               "even if you say yes.")


# chess-site pages where no game against a person can be going on
_NO_GAME = re.compile(r"^(?:lichess\.org\s*[•·|-]\s*free online chess|.*\b(?:puzzles?|training|study|studies|learn|lessons?|practice|"
                      r"preferences|settings|profile|forum|blog|videos?|news|openings?)\b\s*[•·|-]\s*(?:lichess\.org|chess\.com))$", re.I)


def input_refusal(*titles) -> str:
    """Why no click, key or typing may go to these windows: "" when it may. Checked right before every input."""
    for title in titles:
        if title and kind(title) == "blocked" and not _NO_GAME.match(page_title(title)):
            return PERSON_PAGE
    return ""


def why_blocked(title: str, text: str) -> str:
    """The one sentence for a chess-site page where help is refused."""
    if _BOT.search(text or ""):
        return BOT
    name = page_title(title)
    player = re.fullmatch(r"(?:your turn - )?play (\S+)(?: \(\d+\??\))?\s*[•·|-]\s*lichess\.org", name, re.I)
    if player or re.search(r"play chess online\s*[-|]\s*chess\.com|live chess|daily chess", name, re.I):
        return PERSON
    return UNCLEAR


def read(title: str, text: str) -> Position:
    """The position on the page, or Refused / Unclear."""
    what = kind(title)
    if what == "blocked":
        raise Refused(why_blocked(title, text))
    if what == "other":
        return _spar(text)
    if what == "lichess-ai":
        level = _LICHESS_AI.fullmatch(page_title(title)).group(1)
        # the page itself must say so too: a title can be left over from the page before
        if not re.search(rf"stockfish\s+level\s+{level}\b", text, re.I) or _BOT.search(text):
            raise Refused(UNCLEAR)
    if what == "chesscom-ai" and _PERSON_ONLY.search(text):
        raise Refused(UNCLEAR)
    if what.endswith("-ai") and _VARIANT.search(text):
        raise Unclear("this is a chess variant, and I only know standard chess")
    if what.endswith("-board"):
        fens = set(_FEN.findall(text))
        if len(fens) == 1:  # the analysis board's own FEN box: exactly the position on screen
            return Position(_board(fens.pop()), [])
    board, sans = _moves(text, figurines_hidden=what.startswith("chesscom"))
    if what == "lichess-ai" and "from position" in text.lower():
        raise Unclear("this game starts from a set position and the page does not show it")
    if not sans:
        first_move = what == "lichess-ai" and re.search(r"you play the (?:white|black) pieces", text, re.I)
        if not first_move:
            raise Unclear("I see no moves yet, or the page is still loading")
    over = what.endswith("-ai") and (board.is_game_over() or bool(_OVER.search(text)))
    return Position(board, sans, over)


def _board(fen: str):
    import chess
    try:
        board = chess.Board(fen)
    except ValueError:
        raise Unclear("the position on the page does not make sense")
    if not board.is_valid():
        raise Unclear("the position on the page does not make sense")
    return board


def _tokens(text: str):
    text = text.translate(_FIGURINES).translate(_PAWNS)
    text = re.sub(r"(?<![\d.])(\d+)(\.(?:\.\.)?|…)(?=[^\s\d.])", r"\1\2 ", text)  # "1.e4" -> "1. e4"; clock times like 0.4s stay whole
    return text.split()


def _number(token):
    m = re.fullmatch(r"(\d+)(\.|\.\.\.|…)?", token)
    return int(m.group(1)) if m else None


def _replay(tokens, i, board):
    """Play the numbered move list that starts at tokens[i]. Returns (sans, index of the first token that is not part of it)."""
    import chess
    sans, numbered = [], False
    while i < len(tokens):
        token = tokens[i]
        if _number(token) == board.fullmove_number:
            numbered = True
        elif token in ("...", "…", "..") and numbered:
            pass
        elif sans and _SKIP.fullmatch(token):
            pass
        else:
            san = token.rstrip("?!")
            if not re.fullmatch(_SAN, san) or (board.turn == chess.WHITE and not numbered):
                break
            try:
                board.push_san(san)
            except ValueError:
                break
            sans.append(san)
            numbered = False
        i += 1
    return sans, i


def _moves(text: str, figurines_hidden=False):
    """The longest move list on the page that starts at move 1. ([] and a fresh board when there is none.)"""
    import chess
    tokens, best = _tokens(text), (chess.Board(), [], 0)
    for i, token in enumerate(tokens):
        if _number(token) == 1:
            board = chess.Board()
            sans, end = _replay(tokens, i, board)
            if sans and len(sans) >= len(best[1]):
                best = (board, sans, end)
    board, sans, end = best
    if sans:
        # WHY: a list cut short would give an old board. Anything move-like right after where we stopped means we lost our place.
        if any(re.fullmatch(rf"\.?{_SAN}[?!]*|x[a-h][1-8][+#]?", t) for t in tokens[end:end + 4]):
            raise Unclear(f"the move list does not add up at move {board.fullmove_number}")
        if figurines_hidden and _icons_possible(sans):
            raise Unclear("I cannot read the piece icons; in Chess.com settings set Piece Notation to Text")
    return board, sans


def _icons_possible(sans) -> bool:
    """Chess.com draws piece letters as icons, which text does not carry: "Nf3" then reads as "f3". True when that cannot
    be ruled out, meaning no piece letter appears anywhere and some "pawn move" could have been a piece."""
    import chess
    if any(s[0] in "KQRBN" for s in sans):
        return False
    board = chess.Board()
    for san in sans:
        move = board.parse_san(san)
        if san[0] != "O" and any(m.to_square == move.to_square and board.piece_type_at(m.from_square) != chess.PAWN for m in board.legal_moves):
            return True
        board.push(move)
    return False


def _spar(text: str) -> Position:
    """Your Spar page: the move list sits after its Resign button."""
    import chess
    if "Spar" not in text or "Resign" not in text:
        raise Unclear("I do not see your Spar page or a computer chess game in front")
    part = text[text.rfind("Resign") + len("Resign"):]
    # WHY: under the moves come the opponent's name, dates and "+6.3", which would be read as move numbers
    part = re.split(r"Game check|How the mentor|Final position|(?i:\bopponent\b)", part)[0].replace("(book ends)", " ")
    shown = re.search(r"Start position:\s*" + _FEN.pattern, part)
    board = _board(shown.group(1)) if shown else chess.Board()
    if shown:
        part = part[shown.end():]
    start = re.search(r"(?<![\d.])(\d+)\.(\.\.)?", part)
    if not start:
        # WHY the button text: it only reads like this while a game is running. A "Win it" or "Hold it" game shows its
        # own start position; if its line were missing the normal one would be wrong, so that stays refused.
        running = "Abandon and start the next game" in text and not re.search(r"Now (?:win|hold) it|(?:Stockfish|They) played \S", text)
        if shown or running:
            return Position(board, [])
        raise Unclear("I see no moves yet, so I cannot be sure of the position")
    if not shown and (start.group(1) != "1" or start.group(2)):
        raise Unclear("this game starts from a set position and the Spar page does not show it")
    sans = []
    for token in re.sub(r"\d+\.(\.\.)?", " ", part[start.start():]).split():
        if not re.fullmatch(_SAN, token):
            break  # the plan text under the list
        try:
            board.push_san(token)
        except ValueError:
            raise Unclear(f"the move list does not add up at move {board.fullmove_number}")
        sans.append(token)
    if not sans:
        raise Unclear("I could not read the move list")
    return Position(board, sans, board.is_game_over())
