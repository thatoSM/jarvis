"""CI only: run one part of the tests, so that several machines can share them.   python tests/shard.py 2 5

Used on Linux and Windows. Every test file runs in its own Python, so a test can never pass or fail because of which other file ran before it.
`python -m unittest discover tests` still runs the lot in one go."""
import re
import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
# seconds, only for files that take long; used to share the work out evenly, never to leave anything out
SECONDS = {"test_realtest_run1": 70, "test_selftest": 64, "test_browser": 37, "test_live_followup_countdown": 32, "test_live_drops": 28,
           "test_pc_control": 27, "test_replay_1223": 19, "test_log_1153": 17, "test_realtest": 16, "test_silent_and_split": 15,
           "test_pc_verify": 15, "test_final_job": 15, "test_pc_safety_suite": 14, "test_pcbench": 12, "test_permission_and_refusal": 12,
           "test_live_interrupt": 11, "test_followup_overlap": 11, "test_pc_quick_check": 11, "test_replay_1224b": 10, "test_live_sight": 10}
OTHERS = 3
# one test file, with the same reset before every test as the whole set in one go.
# WHY argv[0]: jarvis/config.py reads it to know it is under test, and then never touches the real desktop
CHILD = ("import sys; sys.argv[0] = 'python -m unittest'; sys.path.insert(0, sys.argv[1]); import reset_state, unittest; "
         "unittest.main(module=None, argv=['unittest', 'discover', sys.argv[1], '-p', sys.argv[2], '-v'])")


def split(files, parts):
    """Longest first, each to the part with the least to do. Every file lands in exactly one part."""
    loads, out = [0] * parts, [[] for _ in range(parts)]
    for name in sorted(files, key=lambda f: (-SECONDS.get(f, OTHERS), f)):
        i = loads.index(min(loads))
        loads[i] += SECONDS.get(name, OTHERS)
        out[i].append(name)
    return out


def all_files():
    return sorted(p.stem for p in TESTS.glob("test_*.py"))


def main(part: int, parts: int) -> int:
    sys.stdout.reconfigure(errors="replace")  # a Windows console cannot show every character a test prints
    failed, total = [], 0
    for name in split(all_files(), parts)[part - 1]:
        print(f"===== {name}", flush=True)
        try:
            done = subprocess.run([sys.executable, "-c", CHILD, str(TESTS), name + ".py"], timeout=600,
                                  capture_output=True, text=True, encoding="utf-8", errors="replace")
            output, code = done.stdout + done.stderr, done.returncode
        except subprocess.TimeoutExpired as err:
            output, code = f"TIMED OUT: {err}", 1
        print(output, flush=True)
        ran = re.findall(r"^Ran (\d+) tests?", output, re.M)
        total += int(ran[-1]) if ran else 0
        if code or not ran or ran[-1] == "0":  # a file that ran nothing is a failure, not a quiet pass
            failed.append(name)
    print(f"Part {part} of {parts}: ran {total} tests. " + (f"FAILED in: {', '.join(failed)}" if failed else "All passed."))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]), int(sys.argv[2])))
