"""Reads a chess page as text: which site and kind of game it is, and the board on it.

Engine help is allowed here ONLY on your Spar page, on Lichess or Chess.com against their computer, and on their analysis
boards. A person, a BOT account or anything unclear is refused. This is fixed in code on purpose: there is no setting.
The page's address counts for more than its title on Chess.com: chess.com/play/computer is a game against their computer
(their fair-play policy does not cover those; Lichess allows help against its own computer and not against BOT accounts)."""
import re
import sys
from urllib.parse import urlsplit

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


NO_HELP = ", so I give no analysis, hints or labels."
_BOT_PATH = re.compile(r"/(?:play|game)/computer(?:/|$)")
_PERSON_PATH = re.compile(r"/(?:game/(?:live|daily)|play/online|live)(?:/|$)")
# for the log: only these words of a title or an address are written down, so no user name ever is
_PLAIN_WORDS = set("play chess online against the computer bots bot stockfish level analysis board editor and pgn your turn game live daily "
                   "vs lichess org com free puzzles puzzle lessons learn friend member home analysis computer coach".split())

NO_BOARD = "I can't see the board."
# what your Spar page writes in its tab title (chess-coach, spTitle): the board now, up to 2 moves back, and an end mark
_SPAR_TITLE = re.compile(r"Repertoire drill; SPAR; ply=(\d+); last=([^;\s]+); state=(play|over); fen=([^;]+); base=([^;]+); moves=([^;\s]+); END(?!\w)")


# a page about chess is not a board: a video or a search result is never one
_ABOUT = re.compile(r"(?:-\s*(?:youtube|google search|search|twitch|tiktok)|\bat duckduckgo)$", re.I)
_BOARD_TITLE = re.compile(r"chess\.com|lichess|stockfish|repertoire drill|\bchess (?:spar|drill)\b|\bspar\b.*\bchess\b", re.I)


def chess_title(title: str) -> bool:
    """True only for a real board page: Lichess, Chess.com, Stockfish, or your drill / Spar page."""
    name = page_title(title)
    return not _ABOUT.search(name) and bool(_BOARD_TITLE.search(name))


def without_board(title: str) -> str:
    """The Spar tab title with the board taken out: for anything that goes to a model."""
    return re.sub(r"Repertoire drill; SPAR;.*?(?:END|$)", "Opening repertoire drill", title or "")


class Unclear(Exception):
    """The board cannot be trusted, or help is not allowed here; the message says why."""


class Refused(Unclear):
    """Not allowed here. The message is the whole sentence to say."""


class NoBoard(Unclear):
    """No proven current board. The message is the whole sentence to say."""

    def __init__(self, why=""):
        super().__init__(NO_BOARD)
        self.why = why  # for the log only


class Position:
    def __init__(self, board, sans, over=False, ply=None, source="page"):
        self.board, self.sans, self.over, self.source = board, sans, over, source
        self.ply = len(sans) if ply is None else ply


def page_title(title: str) -> str:
    return _BROWSER_END.sub("", " ".join((title or "").replace("\u200b", "").split()))


def _place(url: str):
    """(site, path) of an address, "" where there is none."""
    if not url:
        return "", ""
    parts = urlsplit(url if "://" in url else "https://" + url)
    return parts.netloc.lower().removeprefix("www."), parts.path.lower().rstrip("/")


def address_kind(url: str) -> str:
    """What a Chess.com address proves: "computer", "person", "other"; "" when it is not Chess.com or was not read."""
    site, path = _place(url)
    if site != "chess.com":
        return ""
    if _BOT_PATH.match(path):
        return "computer"
    return "person" if _PERSON_PATH.match(path) else "other"


def front_address(handle=None) -> str:
    """The address of the web page in front, read from the page itself ("" when it cannot be read)."""
    if sys.platform != "win32":
        return ""
    from . import uia, winfocus
    return str((uia.links(handle or winfocus.front()) or {}).get("url") or "")


def safe_seen(title: str, url: str) -> str:
    """What was seen, for the log: site words only, every other word and every number left out."""
    def plain(text):
        keep = _PLAIN_WORDS | set("12345678")  # 1 to 8: Stockfish's levels
        return re.sub(r"\w+", lambda m: m[0] if m[0].lower() in keep else "#" if m[0].isdigit() else "…", text or "")
    site, path = _place(url)
    if site not in ("chess.com", "lichess.org"):
        address = "not read" if not url else "another site"
    elif site == "lichess.org":
        address = site + ("/…" if path else "")  # a path there is a game id or a user's name
    else:
        address = site + re.sub(r"\d", "#", plain(path))
    shown = re.sub(r"\((\d+)\??\)", "(#)", plain(page_title(title)))
    return f"address {address}, title '{shown}'"


def kind(title: str, url: str = "") -> str:
    """"lichess-ai", "lichess-board", "chesscom-ai", "chesscom-board", "blocked" (another chess-site page) or "other"."""
    name = page_title(title)
    where = address_kind(url)
    if where == "computer":
        return "chesscom-ai"
    if where == "person" or (where == "other" and _CHESSCOM_AI.fullmatch(name)):
        return "blocked"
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


def engine_refusal(title: str, text: str = "", url: str = "") -> str:
    """Why no engine help may be given about this window: "" when it may. Only a game that may be against a person is refused."""
    global _person_page
    name, where = page_title(title), _place(url)
    what = kind(title, url)
    why = ""
    if what == "blocked" and (address_kind(url) or input_refusal(title)):
        why = why_blocked(title, text, url)
    if why == PERSON:
        _person_page = (name, where if url else None)
    elif not why and (where == _person_page[1] if url and _person_page[1] else name == _person_page[0] and bool(name)):
        return PERSON  # WHY: a game against a person stays one until the page changes, however the next reading comes out
    return why


_person_page = ("", None)  # the last page seen to be a game against a person


def why_blocked(title: str, text: str, url: str = "") -> str:
    """The one sentence for a chess-site page where help is refused."""
    if _BOT.search(text or ""):
        return BOT
    name = page_title(title)
    where = address_kind(url)
    if where and _CHESSCOM_AI.fullmatch(name):
        site, path = _place(url)
        return (f"The tab says computer, but the address is {site}{re.sub(r'[0-9]+', '', path).rstrip('/')}, not chess.com/play/computer"
                f"{NO_HELP}")
    if where == "person":
        return PERSON
    player = re.fullmatch(r"(?:your turn - )?play (\S+)(?: \(\d+\??\))?\s*[•·|-]\s*lichess\.org", name, re.I)
    if player or re.search(r"play chess online\s*[-|]\s*chess\.com|live chess|daily chess", name, re.I):
        return PERSON
    return UNCLEAR


def read(title: str, text: str, url: str = "") -> Position:
    """The position on the page, or Refused / Unclear."""
    what = kind(title, url)
    if what == "blocked":
        raise Refused(why_blocked(title, text, url))
    if what == "other":
        return _spar(title)
    if what == "lichess-ai":
        level = _LICHESS_AI.fullmatch(page_title(title)).group(1)
        # the page itself must say so too: a title can be left over from the page before
        if not re.search(rf"stockfish\s+level\s+{level}\b", text, re.I) or _BOT.search(text):
            raise Refused(UNCLEAR)
    # WHY not when the address proves it: a computer game's page has some of these words too (menus, the site's own links)
    if what == "chesscom-ai" and address_kind(url) != "computer" and _PERSON_ONLY.search(text):
        raise Refused("The page has a draw, abort or message button and I could not read its address, so I cannot tell it is a "
                      "computer game" + NO_HELP)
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


def _spar(title: str) -> Position:
    """Your Spar page: the board comes from the tab title and nowhere else. Anything not exactly right is NoBoard."""
    import chess
    found = _SPAR_TITLE.match(page_title(title))
    if not found:
        raise NoBoard("the tab title carries no board")
    ply, last, state, fen, base, moves = found.groups()
    ply = int(ply)
    ucis = [] if moves == "-" else moves.split(",")
    if len(ucis) != min(ply, 2):
        raise NoBoard(f"{len(ucis)} moves in the title at ply {ply}")
    try:
        board, now = chess.Board(base), chess.Board(fen)
        sans, move = [], None
        for uci in ucis:
            move = chess.Move.from_uci(uci)
            if move not in board.legal_moves:
                raise NoBoard(f"{uci} is not legal in the title's base position")
            sans.append(board.san(move))
            board.push(move)
        # WHY parse the page's own notation: it may name more of a square than needed, and that is still the same move
        if (move is None and last != "-") or (move is not None and _last_move(board, last) != move):
            raise NoBoard(f"last={last} is not the last move")
    except ValueError as err:
        raise NoBoard(str(err))
    if not now.is_valid() or board.fen() != now.fen():
        raise NoBoard("the moves in the title do not lead to its position")
    return Position(board, sans, state == "over" or board.is_game_over(), ply=ply, source="tab title")


def _last_move(board, san):
    before = board.copy()
    before.pop()
    return before.parse_san(san)
