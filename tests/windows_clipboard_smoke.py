"""Real Windows clipboard: read, write, the watcher, and a copy marked "do not keep" (what password managers send).
It overwrites the clipboard, so it is meant for CI."""
import os
import sys
import tempfile

os.environ["JARVIS_DATA_DIR"] = tempfile.mkdtemp(prefix="jarvis-clip-")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jarvis import cliphistory, paste, winapi  # noqa: E402


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        sys.exit(1)


before = winapi.clipboard_count()
check(cliphistory.put("first line\nsecond line é"), "text written to the clipboard")
clip = cliphistory.current()
check(clip is not None and clip[0] == "first line\nsecond line é", f"read back the same text: {clip and clip[0]!r}")
seen = cliphistory.watch_once(before, winapi.clipboard_count, cliphistory.current)
check(seen != before and [i["text"] for i in cliphistory.items()] == [clip[0]], "the watcher stored the new copy")
check(paste.put_text("marked do-not-keep"), "copy with the do-not-keep mark written")
clip = cliphistory.current()
check(cliphistory.check(clip)[1] is not None, f"the marked copy is refused (formats seen: {clip[1]})")
cliphistory.watch_once(seen, winapi.clipboard_count, cliphistory.current)
check(len(cliphistory.items()) == 1, "the marked copy is not stored")
