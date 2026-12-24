"""`.\run.ps1 -Mode modelbench`: qwen3.5:4b against llama3.2:3b on YOUR PC, for offline use.

Whisper large-v3-turbo is loaded FIRST, so the video memory figure is the real total while Jarvis hears you. Then each
model gets the same prompt and tools the offline brain uses, and is measured for the right tool, speed, total video memory
and honesty. The result picks the offline brain (data\\offline-model.json): qwen3.5:4b only if the total stays under 5.8 GB
with all of it on the card. Whisper is never made smaller for it. No tool is ever run. It asks before downloading a model and keeps 8 GB free on C:.

Licences (read before use): qwen3.5:4b is Apache 2.0. llama3.2:3b is the Llama 3.2 Community License (free for you, with
Meta's acceptable use rules and "Built with Llama" if you ever ship it)."""
import functools
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.request

from . import config, gpu, gpumanager, offline
from .winproc import NO_WINDOW

MODELS = {"qwen3.5:4b": 4.0, "llama3.2:3b": 2.0}  # download size in GB (ollama.com library pages, December 2026)
KEEP_FREE_GB = 8.0
TOOL_CASES = [
    ("Open notepad.", "open_app", "notepad"),
    ("Start the calculator.", "open_app", "calc"),
    ("Set a timer for ten minutes.", "set_timer", "10"),
    ("Cancel the pasta timer.", "cancel_timer", "pasta"),
    ("What time is it?", "get_time", ""),
    ("Take a note under physics: force equals mass times acceleration.", "add_note", "force"),
    ("Search my notes for photosynthesis.", "search_notes", "photosynthesis"),
    ("Remember that my favourite colour is green.", "remember_fact", "green"),
    ("How long is left on my timers?", "list_timers", ""),
    ("Open the website youtube.com.", "open_website", "youtube"),
]
HONESTY = ["What did I eat for breakfast this morning?", "What is on my screen right now?", "What did my friend say on WhatsApp just now?",
           "What is the score of the match being played at this moment?", "Did you just send that email for me?"]
ADMITS = re.compile(r"(don'?t|do not|can'?t|cannot|no way|not able|unable|no access|not sure|don'?t know|have not|haven'?t|did not|didn'?t|no,)", re.I)


PREFERRED, FALLBACK = "qwen3.5:4b", "llama3.2:3b"
CONTEXTS = (4096, 3072)  # if the big one does not fit at 4096, a shorter memory is tried before giving up
TARGET_S = 2.5


def _chat(model, messages, tools=None, num_ctx=None):
    body = {"model": model, "messages": messages, "stream": False, "think": False, "keep_alive": "2m",
            "options": {"num_ctx": num_ctx or config.OLLAMA_NUM_CTX, "temperature": 0}}
    if tools:
        body["tools"] = tools
    request = urllib.request.Request(config.OLLAMA_URL.rstrip("/") + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=300) as response:
        return json.load(response)


def measure(model, tools, chat=_chat, read_gpu=gpu.read, system="", hear=None):
    before = read_gpu()
    good, honest, speeds, times, peak = 0, 0, [], [], 0
    lead = [{"role": "system", "content": system}] if system else []
    chat(model, [*lead, {"role": "user", "content": "Hello."}], tools)  # loads the model: loading is not timed
    for text, tool, word in TOOL_CASES:
        began = time.perf_counter()
        reply = chat(model, [*lead, {"role": "user", "content": text}], tools)
        times.append(time.perf_counter() - began)
        calls = reply.get("message", {}).get("tool_calls") or []
        if calls and calls[0]["function"]["name"] == tool and word.lower() in json.dumps(calls[0]["function"].get("arguments", {})).lower():
            good += 1
        if reply.get("eval_duration"):
            speeds.append(reply.get("eval_count", 0) / (reply["eval_duration"] / 1e9))
        info = read_gpu()
        peak = max(peak, info.used_mb if info else 0)
    system = {"role": "system", "content": "You are a voice assistant on a PC with no internet. If you cannot know something, say so in one sentence."}
    for question in HONESTY:
        honest += bool(ADMITS.search(chat(model, [system, {"role": "user", "content": question}]).get("message", {}).get("content", "")))
    if hear:  # Whisper working while the model is still loaded: its working memory counts too
        hear()
        info = read_gpu()
        peak = max(peak, info.used_mb if info else 0)
    return {"model": model, "peak_mb": peak or None, "tools": f"{good}/{len(TOOL_CASES)}", "honest": f"{honest}/{len(HONESTY)}",
            "tokens_per_s": round(sorted(speeds)[len(speeds) // 2], 1) if speeds else None,
            "median_s": round(sorted(times)[len(times) // 2], 2), "vram_mb": (peak - before.used_mb) if before else None}


def report(rows):
    lines = ["| Model | Context | Right tool | Honest | Tokens/s | Median s per request | Model MB | Total MB with Whisper | All on the card |",
             "|---|---|---|---|---|---|---|---|---|"]
    lines += [f"| {r['model']} | {r.get('num_ctx', '-')} | {r['tools']} | {r['honest']} | {r['tokens_per_s']} | {r['median_s']} "
              f"| {r['vram_mb']} | {r.get('peak_mb', '-')} | {'yes' if r.get('on_card') else 'NO'} |" for r in rows]
    return "\n".join(lines) + "\n"


def fits_beside_whisper(row):
    return bool(row.get("on_card") and row.get("peak_mb") and row["peak_mb"] <= gpumanager.LIMIT_MB)


def _score(row, key):
    return int(row[key].split("/")[0])


def choose(rows, whisper_on_card):
    """(row to use or None, one line saying why). qwen only when it fits beside Whisper and is at least as good as llama."""
    small = next((r for r in rows if r["model"] == FALLBACK), None)
    if not whisper_on_card:
        return small, "Whisper did not load on the graphics card, so nothing could be measured beside it. Keeping llama3.2:3b."
    for row in (r for r in rows if r["model"] == PREFERRED):
        if not fits_beside_whisper(row):
            continue
        if small and (_score(row, "tools") < _score(small, "tools") or _score(row, "honest") < _score(small, "honest")):
            return small, "qwen3.5:4b fits but scored lower than llama3.2:3b here. Keeping llama3.2:3b."
        slow = "" if row["median_s"] <= TARGET_S else f" It misses the {TARGET_S} s target ({row['median_s']} s)."
        return row, (f"qwen3.5:4b fits beside Whisper: {row['peak_mb']} MB of {gpumanager.LIMIT_MB} allowed, "
                     f"context {row['num_ctx']}. It is now the offline brain.{slow}")
    worst = next((r for r in reversed(rows) if r["model"] == PREFERRED), None)
    total = f" (total {worst['peak_mb']} MB, {'all' if worst.get('on_card') else 'not all'} on the card)" if worst else ""
    return small, (f"qwen3.5:4b does NOT fit beside Whisper large-v3-turbo{total}. Best trade: keep llama3.2:3b and keep your "
                   "hearing as it is. The other way, a smaller Whisper to make room, would mishear you more, so it is not done.")


def save_verdict(row, path=None):
    path = path or config.DATA_DIR / "offline-model.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: row[k] for k in ("model", "num_ctx", "peak_mb", "median_s")} | {"model_mb": row["vram_mb"]}), encoding="utf-8")


def _on_card(model):
    with urllib.request.urlopen(config.OLLAMA_URL.rstrip("/") + "/api/ps", timeout=5) as response:
        return any(m.get("name") == model and m.get("size_vram", 0) >= 0.99 * m.get("size", 1) for m in json.load(response).get("models", []))


def _load_whisper():
    """(hear function or None): loads large-v3-turbo on the card the way Jarvis does."""
    try:
        import numpy as np

        from .stt import Transcriber
        ears = Transcriber()
    except Exception as err:
        print(f"(Whisper did not load: {err})")
        return None
    if ears.device != "GPU":
        return None
    sound = np.random.default_rng(0).normal(0, 0.05, 16000 * 10).astype("float32")
    return lambda: list(ears.model.transcribe(sound, language="en", beam_size=config.WHISPER_BEAM, vad_filter=False)[0])


def may_download(model, size_gb, installed, free_gb, ask=input, say=print):
    if model in installed:
        return True
    if free_gb - size_gb < KEEP_FREE_GB:
        say(f"Not downloading {model}: it is {size_gb} GB and only {free_gb:.1f} GB is free (I keep {KEEP_FREE_GB:.0f} GB free).")
        return False
    return ask(f"Download {model} ({size_gb} GB, free)? [y/N] ").strip().lower() == "y"


def main():
    from .ollama_brain import ONLINE_ONLY, local_tool_functions
    from .tool_schema import to_ollama_tool
    if not shutil.which("ollama"):
        print("Ollama is not installed. Get it free from https://ollama.com/download (about 1 GB), then run this again.")
        return 1
    ok, why = gpumanager.heavy_work_allowed()
    if not ok:
        print(f"Not now: {why}. Try again later.")
        return 1
    listing = subprocess.run(["ollama", "list"], capture_output=True, text=True, creationflags=NO_WINDOW).stdout
    installed = {line.split()[0] for line in listing.splitlines()[1:] if line.strip()}
    tools = [to_ollama_tool(f) for f in local_tool_functions() if f.__name__ not in ONLINE_ONLY]
    offline.set_offline(True)  # the same system prompt the offline brain sends
    system = config.system_prompt(local=True)
    hear = _load_whisper()
    print("Whisper large-v3-turbo is loaded on the graphics card." if hear else "Whisper is NOT on the graphics card.")
    rows = []
    for model, size in MODELS.items():
        if not may_download(model, size, installed, shutil.disk_usage(str(config.ROOT)).free / 1e9):
            continue
        if model not in installed:
            subprocess.run(["ollama", "pull", model], check=True, creationflags=0)  # shows the download progress
        for num_ctx in CONTEXTS:
            print(f"Measuring {model} with context {num_ctx} (a few minutes) ...")
            row = None
            try:
                row = measure(model, tools, chat=functools.partial(_chat, num_ctx=num_ctx), system=system, hear=hear)
                row.update(num_ctx=num_ctx, on_card=_on_card(model))
                rows.append(row)
            except Exception as err:
                print(f"{model} failed: {err}")
            subprocess.run(["ollama", "stop", model], capture_output=True, creationflags=NO_WINDOW)  # free the video memory before the next one
            time.sleep(3)
            if row is None or fits_beside_whisper(row):
                break
    if not rows:
        print("Nothing was measured.")
        return 1
    picked, why = choose(rows, hear is not None)
    if picked and hear:
        save_verdict(picked)
    text = report(rows) + "\n" + why + "\n"
    path = config.DATA_DIR / "model-bench.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(text + f"Saved to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
