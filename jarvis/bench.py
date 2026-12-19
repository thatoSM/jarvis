"""Speech-end -> first-audio benchmark for the Gemini and Ollama backends.
    python -m jarvis.bench                      both backends, 5 prompts each
    python -m jarvis.bench --backends ollama    one backend
    python -m jarvis.bench --runs 3 --out data/bench.md
Each prompt is spoken by Piper (so no microphone is needed), heard by Whisper, answered by the
backend and spoken again, with the same steps as the latency log:
  transcribe + llm_first_sentence + first_speech = recorder done -> first audio ("total"); with_endpoint adds the quiet
  the recorder waits for (ENDPOINT_SILENCE, 0.8 s) = what you really wait, and is what the targets are judged on.
It plays sound through your speakers and uses your real GPU, so the numbers are yours: nothing here is invented."""
import argparse
import os
import statistics
import sys
import tempfile
import time

# Targets (seconds from the end of your speech to the first sound) live in config.LATENCY_TARGETS: Gemini 2, Ollama 3.
PROMPTS = ["What time is it?", "Tell me a short joke.", "What is the capital of France?",
           "Give me one tip for studying.", "What is seventeen times three?"]
COLUMNS = ["transcribe", "llm_first_token", "llm_first_sentence", "first_speech", "total", "with_endpoint"]


def one_run(prompt, brain, stt, speaker, to_16k):
    """Returns a dict of seconds for one spoken prompt."""
    chunks = list(speaker.voice.synthesize(prompt))
    audio = to_16k(chunks)  # not timed: stands in for you speaking
    t0 = time.perf_counter()
    text = stt.transcribe(audio)
    row = {"transcribe": time.perf_counter() - t0}
    spoken = []

    def say(sentence):
        spoken.append(sentence)
        speaker.speak_part(sentence)

    t1 = time.perf_counter()
    answer = brain.ask(text or prompt, on_sentence=say)
    if not spoken:  # nothing streamed: the whole answer is spoken at the end
        row["llm_first_sentence"] = time.perf_counter() - t1
        speaker.speak(answer)
    else:
        row["llm_first_sentence"] = brain.timings.get("first_sentence", time.perf_counter() - t1)
    row["llm_first_token"] = brain.timings.get("first_token", row["llm_first_sentence"])
    speaker.wait()
    row["first_speech"] = speaker.first_speech_seconds() or 0.0
    row["total"] = row["transcribe"] + row["llm_first_sentence"] + row["first_speech"]
    from . import config  # imported here: importing config at module load freezes GEMINI_API_KEY before test_commands sets its fake
    row["with_endpoint"] = row["total"] + config.ENDPOINT_SILENCE
    return row


def run_backend(name, brain, stt, speaker, to_16k, runs=1, prompts=PROMPTS):
    """Warm-up run first (loading the model into VRAM would otherwise ruin the first number)."""
    one_run(prompts[0], brain, stt, speaker, to_16k)
    rows = [one_run(p, brain, stt, speaker, to_16k) for _ in range(runs) for p in prompts]
    return {"backend": name, "rows": rows}


def table(results, target=None) -> str:
    """target=None: each backend is judged on its own target (config.LATENCY_TARGETS)."""
    from . import config
    lines = ["| backend | " + " | ".join(f"{c} median (s)" for c in COLUMNS) + " | p95 with_endpoint (s) | under target? |",
             "|---|" + "---|" * (len(COLUMNS) + 2)]
    for result in results:
        rows = result["rows"]
        median = {c: statistics.median(r[c] for r in rows) for c in COLUMNS}
        totals = sorted(r["with_endpoint"] for r in rows)
        p95 = totals[min(len(totals) - 1, int(len(totals) * 0.95))]
        goal = target if target is not None else config.LATENCY_TARGETS.get(result["backend"], 2.0)
        verdict = "YES" if median["with_endpoint"] < goal else "no"
        lines.append(f"| {result['backend']} | " + " | ".join(f"{median[c]:.2f}" for c in COLUMNS)
                     + f" | {p95:.2f} | {verdict} (target {goal:g}s) |")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--backends", default="ollama,gemini", help="comma list: ollama,gemini")
    parser.add_argument("--runs", type=int, default=2, help="times each prompt is repeated")
    parser.add_argument("--out", help="also write the table to this file")
    args = parser.parse_args(argv)
    os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "bench.db")  # keep your real chat history clean

    import numpy as np
    from . import config
    from .brain import Brain
    from .stt import Transcriber
    from .tts import Speaker

    def to_16k(chunks):  # Piper gives 22.05kHz int16; Whisper wants 16kHz float32
        audio = np.concatenate([c.audio_int16_array for c in chunks]).astype(np.float32) / 32768
        return np.interp(np.linspace(0, len(audio), int(len(audio) * 16000 / chunks[0].sample_rate), endpoint=False),
                         np.arange(len(audio)), audio).astype(np.float32)

    stt, speaker, results = Transcriber(), Speaker(), []
    from .main import warm_up
    warm_up(stt, speaker)  # same start-up warm-up as the real loops, so the table matches what you will hear
    print(f"Whisper on {stt.device}. Sound will play. Backends: {args.backends}")
    for name in [b.strip() for b in args.backends.split(",")]:
        if name == "gemini" and not config.GEMINI_API_KEY:
            print("Skipping gemini: GEMINI_API_KEY is empty.")
            continue
        brain = Brain(fresh=True, prefer=name)
        brain.backends = [b for b in brain.backends if b.name == name]  # no fallback: measure only this one
        print(f"Measuring {name} ...")
        try:
            results.append(run_backend(name, brain, stt, speaker, to_16k, args.runs))
        except Exception as err:
            print(f"{name} failed: {err}")
    if not results:
        sys.exit("Nothing was measured.")
    out = table(results)
    print("\n" + out)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(out + "\n")


if __name__ == "__main__":
    main()
