"""The work behind "Settings > Assistant" in the app: hear a name, test it five times, hear and pick a voice, reset.

Voices come only from Google's fixed list and two stock Piper voices. There is deliberately no way to add a recording of a
real person: nothing here makes, trains or imports a voice."""
import asyncio
import subprocess
import sys
import threading
import time

from . import config, identity, livevoices
from .winproc import NO_WINDOW

TRIES = 5
TRY_SECONDS = 7.0


def info() -> dict:
    return {"name": identity.name(), "custom": identity.is_custom(), "voice": config_voice(),
            "voices": [[v, gender] for v, gender in livevoices.CORE.items()]}


def config_voice() -> str:
    return identity.voice() or config.LIVE_VOICE


def check(name: str) -> dict:
    wanted, warnings = identity.check(name)
    return {"name": wanted, "warnings": warnings}


# ---------- hearing a sample ----------
def _live_sample(voice, text):
    from google import genai
    from google.genai import types

    from . import genai_client
    client = genai_client.live_client(genai, types)
    return asyncio.run(livevoices.sample_pcm(client, types, config.LIVE_MODELS[0], voice, text=text))


def _local_sample(text):
    from .tts import Speaker
    speaker = Speaker()
    speaker.speak(text, local=True)
    speaker.wait()


def say(name: str, voice: str = "", live=_live_sample, play=livevoices.play, local=_local_sample) -> str:
    """Speak "Hello, I am <name>" in `voice` (or the current one). Returns "" or why it could not be done."""
    name = identity.clean(name) or identity.name()
    voice = livevoices.canonical(voice) or config_voice()
    text = f"Hello, I am {name}. Say hey {name} to wake me."
    if voice and config.GEMINI_API_KEY:
        try:
            pcm = live(voice, text)
            if pcm:
                play(pcm)
                return ""
        except Exception as err:
            if livevoices.canonical(voice) and voice != config.LIVE_VOICE:
                return f"Google could not play that voice just now ({type(err).__name__}). Try again in a minute."
    try:
        local(text)  # no chosen online voice, or no internet: the offline voice
    except Exception as err:
        return f"The voice could not be played: {str(err)[:100]}"
    return ""


# ---------- choosing ----------
def _download(model: str) -> bool:
    """One stock Piper voice, about 63 MB, once."""
    if (config.VOICES_DIR / f"{model}.onnx").exists():
        return True
    config.VOICES_DIR.mkdir(parents=True, exist_ok=True)
    done = subprocess.run([sys.executable, "-m", "piper.download_voices", model, "--download-dir", str(config.VOICES_DIR)],
                          capture_output=True, timeout=300, creationflags=NO_WINDOW)
    return done.returncode == 0 and (config.VOICES_DIR / f"{model}.onnx").exists()


def choose_voice(voice: str, download=_download) -> str:
    """Save the online voice and the offline voice that matches it. "" or why nothing was changed."""
    known = livevoices.CORE.get(livevoices.canonical(voice) or "")
    if not known:
        return "That is not one of the free voices."
    offline = identity.OFFLINE_VOICES[known]
    try:
        ready = download(offline)
    except (OSError, subprocess.SubprocessError):
        ready = False
    if not ready:
        return "I could not download the matching offline voice, so nothing changed. Check the internet and try again."
    identity.save(new_voice=livevoices.canonical(voice), offline=offline)
    return ""


def save_name(name: str, aliases=()) -> str:
    wanted, warnings = identity.check(name)
    if not wanted:
        return warnings[0]
    identity.save(new_name=wanted, new_aliases=list(aliases) if aliases else None)
    return ""


# ---------- the five-times test ----------
def _parts():
    from .stt import Transcriber
    from .wake import WakeListener
    listener = WakeListener()
    listener.transcribe = Transcriber().transcribe
    return listener


class NameTest:
    """"Say it five times": the same listener the assistant uses, told the new name, counting how often it woke."""

    def __init__(self, name, parts=_parts, pause=time.sleep):
        self.name, self._parts, self._pause = name, parts, pause
        self.state = {"running": True, "say": "Getting ready (up to a minute the first time)...", "tried": 0, "woke": 0,
                      "heard": [], "aliases": [], "error": ""}

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="name-test").start()
        return self

    def run(self):
        hotwords = config.WHISPER_HOTWORDS
        try:
            with identity.preview(self.name):
                identity.testing_started()
                config.WHISPER_HOTWORDS = f"{self.name}, YouTube, Chrome, Google"
                listener = self._parts()
                heard, hear = [], listener.transcribe

                def transcribe(audio):
                    text = hear(audio)
                    raw = text or getattr(getattr(getattr(hear, "__self__", None), "last", None), "text", "")
                    heard.append(raw)
                    return text
                listener.transcribe = transcribe
                for i in range(1, TRIES + 1):
                    identity.testing_started()
                    heard.clear()
                    self.state["say"] = f"Say “hey {self.name}” now ({i} of {TRIES})"
                    woke = listener.wait_for_wake_word(timeout=TRY_SECONDS)
                    self.state["tried"] = i
                    self.state["woke"] += 1 if woke else 0
                    if not woke:
                        for text in heard:
                            alias = identity.alias_from(text)
                            if alias and alias not in self.state["aliases"]:
                                self.state["aliases"].append(alias)
                    self.state["heard"].append("woke" if woke else "missed")
                    self.state["say"] = "Heard you. Wait..." if woke else "Missed that one. Wait..."
                    self._pause(1.5)
                woke = self.state["woke"]
                self.state["say"] = f"Woke {woke} of {TRIES} times." + (
                    "" if woke >= 4 else " That is weak: try a longer or clearer name.")
        except Exception as err:
            self.state["error"] = f"The test could not run: {type(err).__name__}: {str(err)[:120]}"
        finally:
            config.WHISPER_HOTWORDS = hotwords
            identity.testing_finished()
            self.state["running"] = False
