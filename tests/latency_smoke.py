r"""Measures the two parts of the wait that can be measured without a mic, a key or a model server: Whisper
(speech -> text) and Piper (text -> first audio), with the real models. Run on Windows CI after setup.ps1:
    .\venv\Scripts\python.exe tests\latency_smoke.py
It prints a table (and adds it to the GitHub job summary). Honest limits: this is a shared CI CPU, not your Ryzen 5 3600,
and the language model step is NOT measured here (it needs your Gemini key or your Ollama): run
    .\run.ps1 -Mode bench
on your PC for the whole chain. Not named test_*, so `unittest discover` skips it (it loads real models)."""
import os
import statistics
import sys
import time

os.environ.setdefault("GEMINI_API_KEY", "fake-key")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from jarvis import config, voices  # noqa: E402
from jarvis.stt import Transcriber  # noqa: E402

PROMPTS = ["What time is it?", "Tell me a short joke.", "What is the capital of France?",
           "Give me one tip for studying.", "What is seventeen times three?", "Open notepad please."]
FIRST_SENTENCE = "Sure thing, it is half past four."


def to_16k(chunks):
    audio = np.concatenate([c.audio_int16_array for c in chunks]).astype(np.float32) / 32768
    n = int(len(audio) * 16000 / chunks[0].sample_rate)
    return np.interp(np.linspace(0, len(audio), n, endpoint=False), np.arange(len(audio)), audio).astype(np.float32)


def timed(fn):
    start = time.perf_counter()
    result = fn()
    return result, time.perf_counter() - start


def med(values):
    return statistics.median(values)


def main():
    voice = voices.load_piper()
    # Piper: the very first synthesis is slower than the rest (this is what Speaker warm-up pays at start-up)
    first_piper = timed(lambda: list(voice.synthesize(FIRST_SENTENCE)))[1]
    piper = [timed(lambda: list(voice.synthesize(FIRST_SENTENCE)))[1] for _ in range(5)]
    spoken = [to_16k(list(voice.synthesize(p))) for p in PROMPTS]
    seconds_of_speech = med([len(a) / 16000 for a in spoken])

    whisper = Transcriber()
    results = {}
    first_whisper = timed(lambda: whisper.transcribe(spoken[0]))[1]  # beam 1 (the default), model already loaded
    for beam in (1, 5):
        times, texts = [], []
        for audio in spoken:
            text, secs = timed(lambda: " ".join(s.text.strip() for s in whisper.model.transcribe(
                audio, language="en", vad_filter=True, beam_size=beam, without_timestamps=True,
                condition_on_previous_text=False)[0]).strip())
            times.append(secs)
            texts.append(text)
        results[beam] = (times, texts)
    same = sum(a.lower().strip(".?! ") == b.lower().strip(".?! ") for a, b in zip(results[1][1], results[5][1]))

    # Opt-in speed-ups: smaller Whisper models. Accuracy is scored against the words Piper was given, so it is
    # an upper bound (clean synthetic speech, no accent, no noise): real mics will be worse for the smaller models.
    from faster_whisper import WhisperModel
    norm = lambda t: t.lower().replace("?", "").replace(".", "").replace(",", "").replace("!", "").split()  # noqa: E731
    options = ["| WHISPER_MODEL | median (s) | worst (s) | exact words (of %d) |" % len(PROMPTS), "|---|---|---|---|"]
    medians = {}
    for name in ("tiny.en", "base.en", "small.en"):
        model = WhisperModel(name, device="cpu", compute_type="int8")
        model.transcribe(spoken[0], language="en")  # first call is slower; not what a request pays
        times, exact = [], 0
        for audio, said in zip(spoken, PROMPTS):
            text, secs = timed(lambda: " ".join(x.text.strip() for x in model.transcribe(
                audio, language="en", vad_filter=True, beam_size=1, without_timestamps=True,
                condition_on_previous_text=False)[0]).strip())
            times.append(secs)
            exact += norm(text) == norm(said)
        medians[name] = med(times)
        options.append(f"| {name} | {med(times):.2f} | {max(times):.2f} | {exact} |")
    totals = ["| WHISPER_MODEL | ENDPOINT_SILENCE 0.8 (default) | 0.6 | 0.5 |", "|---|---|---|---|"]
    for name, m in medians.items():
        totals.append(f"| {name} | " + " | ".join(f"{e + m + med(piper):.2f}" for e in (0.8, 0.6, 0.5)) + " |")

    rows = [
        f"Whisper {config.WHISPER_MODEL} on {whisper.device} (int8), {len(PROMPTS)} spoken prompts, median {seconds_of_speech:.1f} s of speech each",
        "",
        "| step | first call (s) | median (s) | worst (s) |",
        "|---|---|---|---|",
        f"| Piper: first sentence ({config.PIPER_VOICE}) | {first_piper:.2f} | {med(piper):.2f} | {max(piper):.2f} |",
        f"| Whisper greedy (WHISPER_BEAM=1, the default) | {first_whisper:.2f} | {med(results[1][0]):.2f} | {max(results[1][0]):.2f} |",
        f"| Whisper beam 5 (the library default) | - | {med(results[5][0]):.2f} | {max(results[5][0]):.2f} |",
        "",
        f"Greedy gave the same words as beam 5 for {same} of {len(PROMPTS)} prompts.",
        f"Speech end -> first sound without the model = {config.ENDPOINT_SILENCE:g} (wait for silence) + {med(results[1][0]):.2f} (Whisper) + {med(piper):.2f} (Piper) "
        f"= {config.ENDPOINT_SILENCE + med(results[1][0]) + med(piper):.2f} s on this CI machine. The model step comes on top.",
        "",
        "Opt-in Whisper models (greedy, CPU int8, same prompts):", "", *options, "",
        "Speech end -> first sound WITHOUT the language model (s), per model and endpoint wait:", "", *totals, "",
        "These are CI-runner numbers: your PC will differ. Run .\\run.ps1 -Mode bench there.",
    ]
    text = "\n".join(rows)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("### Latency parts measured on CI\n\n" + text + "\n")
    for p, t in zip(PROMPTS, results[1][1]):
        print(f"heard: {t!r}  (said: {p!r})")


if __name__ == "__main__":
    main()
