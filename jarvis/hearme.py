r"""`.\run.ps1 -Mode hearme`: does Jarvis hear YOU? (realtest uses a clean computer voice, so it cannot tell.)

You read 30 everyday sentences into your own microphone, once. Each recording is kept in data\hearme on this PC and checked
four ways: the microphone itself, the wake word, Whisper (on this PC) and Google (only if you say yes: the sound is then sent
to Google exactly as when you talk to Jarvis). The report says which words were wrong and which of the four caused it.
-Again checks the saved recordings without reading again. -Delete removes them."""
import argparse
import asyncio
import shutil
import sys
import time
import wave

import numpy as np

from . import followup, identity, config, confirm

RATE = 16000
SENTENCES = [
    "what time is it", "open notepad", "open the calculator", "close the github tab", "switch to the other window",
    "what is six times seven", "set a timer for ten minutes", "what day is it today", "open youtube please", "search for robot arms on google",
    "type weather in the search box", "read what is on my screen", "what does this error say", "turn the volume down", "mute the sound",
    "add a note buy bread and milk", "what do my notes say about physics", "show me my downloads folder", "open a new tab", "go back one page",
    "how much free space do i have", "what is the capital of lesotho", "remind me in five minutes", "open file explorer", "scroll down a bit",
    "cancel the timer", "start the snipping tool", "what did you just do", "close this window", "that is all thank you",
]
assert len(SENTENCES) == 30
CLIPPED_PART, MIN_SPEECH_RATIO = 0.01, 3.0
MIC, WAKE, WHISPER, GOOGLE = "microphone", "wake word", "Whisper", "Google"


def folder():
    return config.DATA_DIR / "hearme"


def delete_all() -> int:
    if not folder().is_dir():
        return 0
    shutil.rmtree(folder(), ignore_errors=True)
    return 1


def clip_path(number):
    return folder() / f"{number:02d}.wav"


def save(number, audio):
    folder().mkdir(parents=True, exist_ok=True)
    with wave.open(str(clip_path(number)), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())


def load(number):
    with wave.open(str(clip_path(number)), "rb") as f:
        return np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def mic_problem(audio) -> str:
    """What is wrong with the recording itself, or ""."""
    if len(audio) < RATE // 2:
        return "nothing was recorded"
    level = np.abs(audio)
    if level.max() < 2 * config.MIN_PEAK_LEVEL:
        return f"far too quiet (peak {level.max():.4f})"
    if np.mean(level >= 0.99) > CLIPPED_PART:
        return "distorted: too loud"
    blocks = np.sqrt(np.mean(np.square(audio[: len(audio) // 512 * 512].reshape(-1, 512)), axis=1))
    quiet, loud = np.percentile(blocks, 10), np.percentile(blocks, 90)
    if loud < MIN_SPEECH_RATIO * max(quiet, 1e-5):
        return "your voice is hardly louder than the room"
    return ""


def wrong_words(said: str, heard: str) -> list:
    """The words of `said` that did not come through ("hey jarvis" and "please" do not count; "ten" and "10" are the same)."""
    want, got = confirm._plain(said), confirm._plain(heard)
    import difflib
    wrong = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, want, got, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if "".join(want[i1:i2]) == "".join(got[j1:j2]):
            continue  # "youtube" and "you tube"
        wrong += [f"{' '.join(want[i1:i2]) or '(nothing)'} -> {' '.join(got[j1:j2]) or '(nothing)'}"]
    return wrong


def judge(number, sentence, audio, wake, whisper, google) -> dict:
    """wake(audio) -> (woke, score). whisper(audio) -> text. google: the text Google heard, or None when it was not asked."""
    row = {"n": number, "said": sentence, "mic": mic_problem(audio), "causes": []}
    if row["mic"]:
        row["causes"] = [MIC]  # nothing further down the line can be blamed for a bad recording
    row["woke"], row["score"] = wake(audio) if len(audio) else (False, 0.0)
    row["whisper"] = whisper(audio) if len(audio) else ""
    row["whisper_wrong"] = wrong_words(sentence, row["whisper"])
    row["google"] = google
    row["google_wrong"] = wrong_words(sentence, google) if google is not None else []
    if not row["mic"]:
        row["causes"] = [name for name, bad in ((WAKE, not row["woke"]), (WHISPER, row["whisper_wrong"]), (GOOGLE, row["google_wrong"])) if bad]
    return row


def report(rows) -> str:
    total = sum(len(confirm._plain(r["said"])) for r in rows) or 1

    def words_right(key):
        missed = sum(len(w.split(" -> ")[0].split()) for r in rows for w in r[key] if not w.startswith("(nothing)"))
        return max(0.0, 100.0 * (1 - missed / total))
    asked_google = any(r["google"] is not None for r in rows)
    count = {cause: sum(cause in r["causes"] for r in rows) for cause in (MIC, WAKE, WHISPER, GOOGLE)}
    out = ["# Does Jarvis hear you?", "", f"{len(rows)} sentences. Woke on \"hey jarvis\": {sum(r['woke'] for r in rows)}/{len(rows)}. "
           f"Words right: Whisper {words_right('whisper_wrong'):.0f}%, "
           + (f"Google {words_right('google_wrong'):.0f}%." if asked_google else "Google not tested."), "",
           "Sentences with a problem, by cause: " + ", ".join(f"{cause} {n}" for cause, n in count.items()) + ".", "",
           "| # | you said | cause | wrong words (Whisper) | wrong words (Google) | mic | wake score |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["causes"]:
            out.append(f"| {r['n']} | {r['said']} | {', '.join(r['causes'])} | {'; '.join(r['whisper_wrong'])} | "
                       f"{'; '.join(r['google_wrong'])} | {r['mic']} | {r['score']:.2f} |")
    if not any(r["causes"] for r in rows):
        out.append("| - | none | - | - | - | - | - |")
    return "\n".join(out) + "\n"


# ---------- the real microphone, wake word, Whisper and Google ----------
def record(numbers, mic, say=print, pause=time.sleep):
    from .enrol import measure_noise, record_phrase
    say("\nRead each sentence once, the way you normally talk to Jarvis. Start with \"hey jarvis\".\n")
    with mic.listen("float32") as stream:
        for n in numbers:
            say(f"[{n}/{len(SENTENCES)}] Say:  \"Hey Jarvis, {SENTENCES[n - 1]}\"")
            pause(0.3)
            ambient = measure_noise(stream)
            say("      Speak now!")
            audio = record_phrase(stream, ambient=ambient)
            save(n, audio)  # also when empty: "nothing was recorded" is a finding, not something to repeat


def real_wake():
    from .wake import SPEECH_PROB, VAD_BLOCK, WAKE_BLOCK, WakeListener
    listener = WakeListener()

    def wake(audio):
        listener.rearm()
        samples = np.concatenate([np.zeros(RATE), audio, np.zeros(RATE // 2)]).astype(np.float32)
        best, streak, woke, speech, pending = 0.0, 0, False, False, np.zeros(0, np.int16)
        for at in range(0, len(samples) - VAD_BLOCK + 1, VAD_BLOCK):  # the same steps as WakeListener's own loop
            frame = samples[at:at + VAD_BLOCK]
            speech = listener.vad.process(frame) >= SPEECH_PROB
            pending = np.concatenate([pending, np.clip(frame * 32768.0, -32768, 32767).astype(np.int16)])
            while len(pending) >= WAKE_BLOCK:
                chunk, pending = pending[:WAKE_BLOCK], pending[WAKE_BLOCK:]
                score = float(listener.wake.predict(listener._boost(chunk, speech))["hey_jarvis"])
                best = max(best, score)
                streak = streak + 1 if score >= config.WAKE_THRESHOLD else 0
                woke = woke or streak >= config.WAKE_FRAMES or score >= config.WAKE_STRONG
        return woke, best
    return wake


async def _google_one(client, types, model, audio):
    from .gain import AutoGain
    gain = AutoGain(block_seconds=1024 / RATE)  # Live hears the lifted microphone, so this does too
    language = {"language_codes": [config.LIVE_LANGUAGE]} if config.LIVE_LANGUAGE else {}
    cfg = types.LiveConnectConfig(response_modalities=["AUDIO"], system_instruction="Reply with the single word ok.",
                                  input_audio_transcription=types.AudioTranscriptionConfig(**language))
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    pcm = np.concatenate([pcm, np.zeros(RATE * 2, np.int16)])  # quiet afterwards, so Google knows you finished
    heard = []
    async with client.aio.live.connect(model=model, config=cfg) as session:
        async def send():
            for at in range(0, len(pcm), 1024):
                chunk = gain.apply(pcm[at:at + 1024]).tobytes()
                await session.send_realtime_input(audio=types.Blob(data=chunk, mime_type=f"audio/pcm;rate={RATE}"))
                await asyncio.sleep(1024 / RATE)
        sender = asyncio.create_task(send())

        async def receive():
            async for message in session.receive():
                content = getattr(message, "server_content", None)
                part = getattr(content, "input_transcription", None)
                if part is not None and part.text:
                    heard.append(part.text)
                if getattr(content, "turn_complete", False):
                    return
        try:
            await asyncio.wait_for(receive(), len(pcm) / RATE + 15)
        except asyncio.TimeoutError:
            pass
        finally:
            sender.cancel()
    return "".join(heard).strip()


def real_google():
    from google import genai
    from google.genai import types
    from .genai_client import live_client
    client = live_client(genai, types)
    working = []

    def google(audio):
        error = None
        for model in working or config.LIVE_MODELS:
            try:
                text = asyncio.run(_google_one(client, types, model, audio))
            except Exception as err:
                error = err
                continue
            working[:] = [model]
            return text
        print(f"      (Google could not be asked: {str(error)[:100]})")
        return None
    return google


def run(numbers, wake, whisper, google, say=print):
    rows = []
    for n in numbers:
        audio = load(n)
        rows.append(judge(n, SENTENCES[n - 1], audio, wake, whisper, google(audio) if google and len(audio) else None))
        say(f"[{n}/{len(SENTENCES)}] {', '.join(rows[-1]['causes']) or 'heard correctly'}")
    text = report(rows)
    (folder() / "REPORT.md").write_text(text, encoding="utf-8")
    return text


def main(argv=None, ask=input) -> int:
    identity.filter_console()
    ap = argparse.ArgumentParser(description="Read 30 sentences; see what Jarvis hears wrong and why")
    ap.add_argument("--again", action="store_true", help="check the saved recordings again, without reading")
    ap.add_argument("--delete", action="store_true", help="delete the recordings and the report")
    args = ap.parse_args(argv)
    if args.delete:
        print("Deleted your recordings and the report." if delete_all() else "There was nothing to delete.")
        return 0
    numbers = list(range(1, len(SENTENCES) + 1))
    if args.again:
        numbers = [n for n in numbers if clip_path(n).exists()]
        if not numbers:
            print("There are no saved recordings. Run  .\\run.ps1 -Mode hearme")
            return 1
    else:
        from .mic import SharedMic
        mic = SharedMic().start()
        try:
            record(numbers, mic)
        finally:
            mic.close()
    use_google = bool(config.GEMINI_API_KEY) and confirm.is_yes(
        ask("\nAlso test Google's hearing? The 30 recordings are then sent to Google, as when you talk to Jarvis. (yes/no) "))
    print("Checking the recordings. This takes a few minutes.")
    from .stt import Transcriber
    stt = Transcriber()
    wake = (lambda audio: (followup.mentions_wake(stt.transcribe(audio)), 0.0)) if identity.is_custom() else real_wake()  # other names wake by words
    print(run(numbers, wake, stt.transcribe, real_google() if use_google else None))
    print(f"Report: {folder() / 'REPORT.md'}\nYour recordings are in {folder()}. Delete them with  .\\run.ps1 -Mode hearme -Delete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
