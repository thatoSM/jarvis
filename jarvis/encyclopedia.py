r"""An offline encyclopedia: a Wikipedia ".zim" file (made by Kiwix) in data\encyclopedia.

Answers are sentences copied from the article, with its name, so nothing is made up. When no article clearly fits, this
says nothing and the model answers, labelled "from memory". Nothing is downloaded unless you say yes:

  .\run.ps1 -Mode encyclopedia     asks first; about 1 GB

Text: Wikipedia, CC BY-SA 4.0. Reader: libzim (GPL-3.0-or-later), installed only when you say yes."""
import re
import shutil
import subprocess
import sys
import urllib.request
from html.parser import HTMLParser

from . import config

FOLDER = config.DATA_DIR / "encyclopedia"
NAME = "wikipedia_en-simple_all_nopic_2026-09.zim"  # Simple English: short, plain sentences, good to hear
URL = "https://download.kiwix.org/zim/wikipedia/" + NAME
SIZE_GB = 1.0
SENTENCES = 2
_ASK = [  # (pattern, the word the sentence must contain; None = the opening sentences)
    (r"(?:who|what) (?:is|was|are|were) (?:the |a |an )?(?P<word>capital|currency|population|president|author|height) of (?:the )?(?P<title>.+)", "word"),
    (r"(?:who|what) (?:is|was|are|were) (?:a |an |the )?(?P<title>.+)", None),
    (r"(?:tell me about|describe|define|explain) (?:a |an |the )?(?P<title>.+)", None),
    (r"when (?:was|were|is) (?P<title>.+?) born", "born"),
    (r"where (?:is|are) (?:the )?(?P<title>.+)", None),
]
_open = {}  # path -> Archive


class _Paragraphs(HTMLParser):
    """The text of the article's paragraphs; tables, boxes and footnote marks are left out."""
    SKIP = {"table", "style", "script", "sup", "figure"}

    def __init__(self):
        super().__init__()
        self.found, self._in, self._skip = [], False, 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag == "p" and not self._skip:
            self._in = True
            self.found.append("")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag == "p":
            self._in = False

    def handle_data(self, data):
        if self._in and not self._skip:
            self.found[-1] += data


def sentences(html: str):
    reader = _Paragraphs()
    reader.feed(html)
    text = " ".join(" ".join(p.split()) for p in reader.found if len(p.split()) > 5)
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text) if s]


def path():
    return next(iter(sorted(FOLDER.glob("*.zim"), reverse=True)), None)


def _archive():
    found = path()
    if found is None:
        return None
    if found not in _open:
        from libzim.reader import Archive
        _open[found] = Archive(found)
    return _open[found]


def _article(archive, title):
    """(title, html) of the article with exactly this name, following redirects. Close is not good enough."""
    for name in dict.fromkeys([title, title[:1].upper() + title[1:], title.title()]):
        if archive.has_entry_by_title(name):
            entry = archive.get_entry_by_title(name)
            while entry.is_redirect:
                entry = entry.get_redirect_entry()
            return entry.title, bytes(entry.get_item().content).decode("utf-8", "replace")
    return None


def answer(question: str):
    """A quoted answer that names its article, or None."""
    text = re.sub(r"^\W*(?:(?:hey )?jarvis\W+)?", "", (question or "").strip(), flags=re.I).rstrip("?.! ")
    try:
        archive = _archive()
        if archive is None:
            return None
        for pattern, word in _ASK:
            m = re.fullmatch(pattern, text, re.I)
            if not m or not (article := _article(archive, m.group("title").strip())):
                continue
            lines = sentences(article[1])
            if word:
                wanted = m.group("word") if word == "word" else word
                lines = [s for s in lines if re.search(rf"\b{wanted}\b", s, re.I)][:1]
            if lines:
                date = re.search(r"\d{4}-\d{2}", path().name)
                copy = f" (copy from {date.group(0)})" if date else ""
                return f"From offline Wikipedia{copy}, article {article[0]}: " + " ".join(lines[:SENTENCES])
    except Exception as err:  # a damaged file or no reader must never stop the answer
        print(f"(offline encyclopedia: {err})")
    return None


def download(ask=input, say=print):
    if path():
        say(f"Already there: {path()}")
        return 0
    free = shutil.disk_usage(str(config.ROOT)).free / 1e9
    if free - SIZE_GB < 8:
        say(f"Not downloading: it is {SIZE_GB} GB and only {free:.1f} GB is free (I keep 8 GB free).")
        return 1
    if ask(f"Download {NAME} (about {SIZE_GB} GB, free, Wikipedia text CC BY-SA 4.0) and its reader libzim "
           "(GPL-3.0, about 20 MB)? [y/N] ").strip().lower() != "y":
        say("Nothing was downloaded.")
        return 1
    subprocess.run([sys.executable, "-m", "pip", "install", "libzim==4.1.0"], check=True, creationflags=0)  # 0: shows pip's progress
    FOLDER.mkdir(parents=True, exist_ok=True)
    part = FOLDER / (NAME + ".part")
    request = urllib.request.Request(URL, headers={"User-Agent": "desktop-assistant/1.0"})
    with urllib.request.urlopen(request, timeout=60) as reply, open(part, "wb") as out:
        total, done = int(reply.headers.get("Content-Length") or 0), 0
        while block := reply.read(1 << 20):
            out.write(block)
            done += len(block)
            if total and done % (50 << 20) < (1 << 20):
                say(f"  {100 * done // total}%")
    if total and done != total:
        say("The download stopped early. Run this again.")
        return 1
    part.replace(FOLDER / NAME)
    say(f"Saved to {FOLDER / NAME}")
    return 0


if __name__ == "__main__":
    sys.exit(download())
