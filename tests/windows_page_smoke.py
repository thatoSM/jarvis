"""On a real Windows: realtest's own test page, opened the way realtest opens it (Chrome first, new profile), is visible,
uncovered and still. A picture of the screen is saved so a person can look."""
import base64
import io
import os
import sys
import time
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis import screenread  # noqa: E402
from jarvis.pcbench import env  # noqa: E402
from jarvis.realtest import run  # noqa: E402


def show(png):
    """The picture as text in the log, small: decode the base64 to look at it where artifacts cannot be downloaded."""
    img = Image.open(io.BytesIO(png)).convert("RGB")
    img.thumbnail((800, 800))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=45)
    print("PICTURE " + base64.b64encode(buf.getvalue()).decode())


def main():
    world = run.World()
    try:
        exe = world._browser_exe()
        print("browser:", exe)
        assert exe.lower().endswith("chrome.exe"), "Chrome was not picked first"
        for n in range(2):  # a second new profile must be as clean as the first
            world.begin()
            try:
                world.page()
            except run.CouldNotCheck:
                print("windows:", ascii([(t, c) for _h, t, c in env.windows()]))
                print("front:", ascii(env.foreground_title()))
                (Path(os.environ.get("RUNNER_TEMP", ".")) / "testpage-failed.png").write_bytes(screenread._grab_local())
                raise
            problem = world.page_problem()
            print(f"profile {n + 1}: {problem or 'visible, uncovered and still'}")
            time.sleep(8)  # late popups (sign-in, sync) come after the page
            late = world.page_problem()
            text = env.inside_window(world.window)
            png = screenread._grab_local()
            (Path(os.environ.get("RUNNER_TEMP", ".")) / f"testpage-{n + 1}.png").write_bytes(png)
            show(png)
            assert not problem and not late, problem or late
            assert "NAME: Send" in text, "the page's Send button was not found"
            assert "syncing" not in text.lower(), "a sync notice is over the page"
            world.cleanup()
        print("page: OK")
    finally:
        world.close()


if __name__ == "__main__":
    main()
