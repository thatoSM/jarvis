"""Soak test: hours of use, squeezed into minutes. `python -m jarvis.soak --hours 1`

Simulated: every frame of that many hours of microphone audio goes through the real shared microphone and mic check, and one
request a minute goes through the real reply path with a pretend model and voice. It looks for three things: memory that keeps
growing, a microphone that stops delivering, and replies that get slower. It is NOT a test of real audio hardware or models."""
import argparse
import contextlib
import gc
import io
import sys
import threading
import time
import tracemalloc

import numpy as np

from . import michealth, mic as micmod

FRAMES_PER_MINUTE = 60 * 16000 // 512
MAX_GROWTH_MB = 20.0
MAX_SLOWDOWN = 3.0


class _Stream:
    def __init__(self, gate):
        self.gate, self.noise = gate, np.random.default_rng(1).normal(0, 0.002, 512).astype(np.float32)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        self.gate.acquire()
        return self.noise.reshape(-1, 1), False


class _Brain:
    def ask(self, text, on_sentence=None):
        return "It is done."

    def take_notice(self):
        return None


def run(hours, say=print):
    from . import main
    gate = threading.Semaphore(0)
    mic = micmod.SharedMic(open_stream=lambda: _Stream(gate), recover=True).start()
    health = michealth.MicHealth(lambda words: None)
    minutes = max(2, int(hours * 60))
    times, baseline, threads = [], None, threading.active_count()
    tracemalloc.start()
    try:
        with mic.listen() as stream:
            for minute in range(minutes):
                for _ in range(FRAMES_PER_MINUTE):
                    gate.release()
                    block, _ = stream.read(512)
                    health.feed(block)
                began = time.perf_counter()
                with contextlib.redirect_stdout(io.StringIO()):
                    main.reply(_Brain(), f"tell me something number {minute}")
                times.append(time.perf_counter() - began)
                if minute == min(5, minutes - 1):
                    gc.collect()
                    baseline = tracemalloc.get_traced_memory()[0]
        gc.collect()
        growth = (tracemalloc.get_traced_memory()[0] - baseline) / 1e6
        alive = mic._thread.is_alive() and mic.error is None
    finally:
        tracemalloc.stop()
        gate.release()
        mic.close()
    fifth = max(1, len(times) // 5)
    slowdown = float(np.median(times[-fifth:]) / max(np.median(times[:fifth]), 1e-3))
    result = {"hours": minutes / 60, "frames": mic.frames, "requests": len(times), "growth_mb": round(growth, 2),
              "slowdown": round(slowdown, 2), "mic_alive": alive, "extra_threads": threading.active_count() - threads}
    result["ok"] = alive and growth < MAX_GROWTH_MB and slowdown < MAX_SLOWDOWN and result["extra_threads"] <= 1
    say(("PASS " if result["ok"] else "FAIL ") + ", ".join(f"{k}={v}" for k, v in result.items() if k != "ok"))
    return result


def main_cli(argv=None):
    p = argparse.ArgumentParser(prog="jarvis.soak")
    p.add_argument("--hours", type=float, default=1.0)
    return 0 if run(p.parse_args(argv).hours)["ok"] else 1


if __name__ == "__main__":
    sys.exit(main_cli())
