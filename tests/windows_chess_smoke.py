"""On a real Windows: the real Stockfish download, then the chess tool on a board read out of a real browser.

The page is a stand-in with Lichess's title and move list layout, served from disk: it is not the real site."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis import chess_setup, chesspage, sight, stockfish as engine, winfocus  # noqa: E402
from jarvis.tools import tabs  # noqa: E402,F401
from jarvis.tools.chess_tool import stockfish  # noqa: E402
from windows_uia_smoke import browser  # noqa: E402

MOVES = ("<l4x style='display:flex;flex-wrap:wrap;width:200px'><i5z>1</i5z><kwdb>e4</kwdb><kwdb>e5</kwdb><i5z>2</i5z><kwdb>Nf3</kwdb>"
         "<kwdb>Nc6</kwdb></l4x>")


def get(url):
    """The setup's own download, with the runner's token for the release list so CI does not hit GitHub's anonymous limit."""
    token = os.environ.get("GITHUB_TOKEN")
    if url == chess_setup.LATEST and token:
        return urllib.request.urlopen(urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": "jarvis-ci"}), timeout=60).read()
    return chess_setup._get(url)


def show(folder, name, title, body):
    page = folder / f"{name}.html"
    page.write_text(f"<!doctype html><meta charset='utf-8'><title>{title}</title><body>{body}", encoding="utf-8")
    process = subprocess.Popen([browser(), f"--user-data-dir={folder / name}", "--no-first-run", "--no-default-browser-check",
                                "--disable-sync", "--new-window", "--start-maximized", page.as_uri()])
    end = time.monotonic() + 60
    while not winfocus.focus(lambda t: title in t.replace("\u200b", ""), wait=1.0):
        assert time.monotonic() < end, f"{title!r} did not come to the front"
        time.sleep(1)
    time.sleep(3)
    print("front:", ascii(sight.foreground_title()))
    return process


def kill(process):
    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)


def main():
    assert chess_setup.main(ask=lambda q: print(q, "yes") or "yes", get=get) == 0, "the download failed"
    print("engine:", engine.engine_path())
    assert engine.engine_path().lower().endswith(".exe")
    folder, open_ = Path(tempfile.mkdtemp()), []
    try:
        open_.append(show(folder, "computer", "Play Stockfish level 3 • lichess.org",
                          f"<p>You play the white pieces</p><p>Stockfish level 3</p>{MOVES}"))
        assert chesspage.kind(sight.foreground_title()) == "lichess-ai", ascii(sight.foreground_title())
        began, reply = time.monotonic(), None
        while time.monotonic() - began < 30:  # Chrome may need a moment to offer its text
            reply = stockfish("Bc4")
            if reply.status == "ok":
                break
            print("not yet:", reply)
            time.sleep(1)
        print(f"verdict: {reply}")
        assert reply.status == "ok" and "Bc4 (bishop f1 to c4)" in reply and "from a picture" not in reply, str(reply)
        open_.append(show(folder, "person", "Play mxolisi_m (1532) • lichess.org", f"<p>mxolisi_m 1532</p>{MOVES}"))
        refused = stockfish()
        print("person:", refused.say)
        assert refused.say == chesspage.PERSON
        print("chess: OK")
    finally:
        for process in open_:
            kill(process)


if __name__ == "__main__":
    main()
