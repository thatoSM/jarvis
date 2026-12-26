"""CI only: is the offline brain of this branch as fast as the one it will be merged into, on the same machine?
python tests/offline_speed.py <folder of the old version> <folder of the new version>

The two take turns, so a slow minute of the machine hits both. Each run is its own process with the same questions."""
import statistics
import subprocess
import sys

ROUNDS = 3
SLOWER = 1.10  # a difference under 10% is noise on a shared machine
ASK = """
import sys, tempfile, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from jarvis import config, memory, offline
from jarvis.ollama_brain import OllamaBrain
folder = Path(tempfile.mkdtemp())
memory.DB_PATH, config.FORCE_OFFLINE = folder / "s.db", True
offline.set_offline(True)
brain = OllamaBrain()
brain.ask("Hello.")  # loads the model and reads the instructions once, as "hey jarvis" does
for question in ("Say good morning.", "Give me one word for happy.", "Name a colour.", "Say thank you in French."):
    began, first = time.perf_counter(), []
    brain.ask(question, on_sentence=lambda s: first or first.append(time.perf_counter()))
    print("TIME", first[0] - began if first else time.perf_counter() - began)
"""


def seconds(folder):
    done = subprocess.run([sys.executable, "-c", ASK, folder], cwd=folder, capture_output=True, text=True, timeout=900)
    found = [float(line.split()[1]) for line in done.stdout.splitlines() if line.startswith("TIME")]
    if len(found) != 4:
        sys.exit(done.stdout + done.stderr)
    return found


def main(old, new):
    times = {old: [], new: []}
    for _ in range(ROUNDS):
        for folder in (old, new):
            times[folder] += seconds(folder)
    before, after = (statistics.median(times[f]) for f in (old, new))
    print(f"First sentence, median: old {before:.2f} s, new {after:.2f} s")
    return 0 if after <= before * SLOWER else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
