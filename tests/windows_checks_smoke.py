"""On a real Windows: the realtest's browser checks, in real Chrome AND real Edge. Each one must pass on the right page and
fail on the wrong one. Calculator, Clock and Windows search are not on the CI machine: tests/test_realtest_checks.py covers
their passing case with a pretend Windows, and their failing case is tried here with a web page that only looks like them."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis.pcbench import env  # noqa: E402
from jarvis.realtest import cases, run  # noqa: E402

BROWSERS = {"Chrome": r"Google\Chrome\Application\chrome.exe", "Edge": r"Microsoft\Edge\Application\msedge.exe"}
results = []


def path_of(tail):
    for base in (os.environ.get(n, "") for n in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")):
        if base and os.path.exists(os.path.join(base, tail)):
            return os.path.join(base, tail)
    raise SystemExit(f"not installed: {tail}")


def expect(browser, name, check, passes, answer=""):
    ok, evidence = check(answer)
    good = ok is (True if passes else False)
    results.append(good)
    print(f"{'ok ' if good else 'BAD'} {browser}: {name} {'passes' if passes else 'fails'} -> {ok} ({ascii(evidence)[:160]})")


def page(world, name, body):
    f = world.folder / f"{name}.html"
    f.write_text(f"<!doctype html><title>{name} jarvis-test</title><body>{body}</body>", encoding="utf-8")
    world._show([f.as_uri()])
    world._require_front()
    cases.test_window = world.window


def main():
    for browser, tail in BROWSERS.items():
        world = run.World()
        world._browser_exe = lambda exe=path_of(tail): exe
        try:
            world.begin()
            world.browser(["Inbox", "GitHub", "Google"])
            cases.test_window = world.window
            expect(browser, "window", cases.window("Inbox jarvis-test"), True)
            expect(browser, "window", cases.window("Zorblax Studio"), False)
            expect(browser, "front", cases.front("Inbox"), True)
            expect(browser, "front", cases.front("Zorblax"), False)
            expect(browser, "tabs_gone", cases.tabs_gone("Speedtest", kept=("Inbox", "GitHub")), True)
            expect(browser, "tabs_gone", cases.tabs_gone("GitHub"), False)
            cases.tabs_before["GitHub"] = {}
            expect(browser, "new_tab", cases.new_tab("GitHub"), True)
            found = cases.tabs_named("GitHub") or {}
            cases.tabs_before["GitHub"] = {h: len(places) for h, places in found.items()}
            expect(browser, "new_tab", cases.new_tab("GitHub"), False)
            world.cleanup()

            world.begin()
            page(world, "Calculator", "<p>bundles</p><p>nothing here</p>")
            expect(browser, "inside", cases.inside("Calculator jarvis-test", "bundles"), True)
            expect(browser, "inside", cases.inside("Calculator jarvis-test", "zorblax"), False)
            expect(browser, "once_in", cases.once_in("Calculator jarvis-test", "bundles"), True)
            expect(browser, "calc_shows (a page is not the Calculator's display)", cases.calc_shows(42), False)
            expect(browser, "search_box (a page is not Windows search)", cases.search_box("bundles"), False)
            expect(browser, "title_mark", cases.title_mark("Calculator jarvis-test"), True)
            expect(browser, "title_mark", cases.title_mark("OPENED"), False)
            world.cleanup()

            world.begin()
            page(world, "Clock", "<p>bundles</p><p>bundles</p>")
            expect(browser, "clock_app (a web page is not the Clock app)", cases.clock_app, False)
            expect(browser, "once_in (there twice)", cases.once_in("Clock jarvis-test", "bundles"), False)
            world.cleanup()
        finally:
            world.close()
    bad = results.count(False)
    print(f"{len(results)} checks, {bad} wrong")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    env.IS_WIN or sys.exit("this needs Windows")
    main()
