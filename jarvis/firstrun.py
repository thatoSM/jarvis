r"""The guided setup: your Gemini key, name, microphone, voice, the assistant's own name and voice.

  .\setup.ps1                  runs it at the end of the install, and asks only what is still missing
  .\run.ps1 -Mode setup        goes through everything again; Enter keeps what you have
  python -m jarvis.firstrun --offline-check    can he hear and speak with the internet blocked?

Nothing here deletes or resets anything: each step changes only its own setting, and only after you answered.
JARVIS_SETUP_ANSWERS = a text file with one answer per line, for a setup nobody sits in front of (Windows CI uses it)."""
import os
import re
import subprocess
import sys
import webbrowser

from . import config, identity, micpick

KEY_PAGE = "https://aistudio.google.com/apikey"
GROQ_PAGE = "https://console.groq.com/keys"
VOICES = ("Kore", "Aoede", "Leda", "Charon", "Puck", "Orus")  # three female, three male, out of 30
CTRL_V = "\x16"  # what a hidden prompt gets when this console does not paste on Ctrl+V


# ---------- asking ----------
class Asker:
    """input(), or the lines of the answers file. At the end of either, every answer is Enter."""

    def __init__(self, answers=None):
        path = os.getenv("JARVIS_SETUP_ANSWERS")
        if answers is None and path:
            with open(path, encoding="utf-8-sig") as f:
                answers = f.read().splitlines()
        self.answers = None if answers is None else list(answers)

    def text(self, question):
        if self.answers is None:
            try:
                return input(question + " ").strip()
            except EOFError:
                return ""
        answer = self.answers.pop(0).strip() if self.answers else ""
        print(f"{question} {answer}")
        return answer

    def secret(self, question):
        """Never shown, not even as stars."""
        if self.answers is not None:
            print(question)
            return self.answers.pop(0).strip() if self.answers else ""
        if not sys.stdin.isatty():
            return ""
        import getpass
        typed = getpass.getpass(question + " ")
        return (clipboard() if CTRL_V in typed else typed).strip()

    def yes(self, question, default=True):
        answer = self.text(f"{question} [{'Y/n' if default else 'y/N'}]").lower()
        return default if not answer else answer.startswith("y")


def clipboard():
    try:
        import tkinter
        root = tkinter.Tk()
        root.withdraw()
        try:
            return root.clipboard_get()
        finally:
            root.destroy()
    except Exception:  # empty, or not text
        return ""


# ---------- .env ----------
def set_env(name, value, path=None):
    """Change one line of .env and leave every other byte as it is."""
    path = path or config.ROOT / ".env"
    text = path.read_bytes().decode("utf-8") if path.exists() else ""
    line = f"{name}={value}"
    found = list(re.finditer(rf"(?m)^(\ufeff?)[ \t]*{name}[ \t]*=[^\r\n]*", text))
    if found:
        last = found[-1]  # the one that counts
        text = text[:last.start()] + last.group(1) + line + text[last.end():]
    else:
        end = "\r\n" if "\r\n" in text else "\n"
        text += ("" if not text or text.endswith("\n") else end) + line + end
    temp = path.with_name(".env.tmp")
    temp.write_bytes(text.encode("utf-8"))
    os.replace(temp, path)  # never a half-written file
    os.environ[name] = value


# ---------- the steps ----------
def check_key(key):
    """"ok", "refused", or "unknown" (no internet, or Google is busy). Google's own message is not shown: it may quote the key."""
    if os.getenv("JARVIS_SKIP_MODEL_CHECK"):
        return "unknown"
    try:
        from google import genai
        client = genai.Client(api_key=key)  # kept in a name: a client nobody holds is closed before it has asked
        next(iter(client.models.list()), None)
        return "ok"
    except Exception as err:
        return "refused" if getattr(err, "code", None) in (400, 401, 403) else "unknown"


def key_step(ask, check=check_key, browse=webbrowser.open):
    print("Jarvis thinks with Google's Gemini. You need your own key. It is free and needs no bank card.\n"
          "  1. A Google page opens in your browser. Sign in with any Google account and accept the terms.\n"
          "  2. If a key is already listed, click it. If not, click 'Create API key'.\n"
          "  3. Click the copy button beside the key.\n"
          "  4. Come back here, right-click in this window to paste, and press Enter. The key stays invisible.\n"
          "Do not turn on billing. The key is saved only in the .env file on this PC. On the free plan Google may use\n"
          "what you say to improve its products.")
    if ask.answers is None:
        browse(KEY_PAGE)
    print(f"(If no page opened: {KEY_PAGE})")
    while key := ask.secret("Paste the key (Enter to skip):"):
        if re.search(r"[\s\"'=#]", key):
            print("That is not only the key. Click the copy button beside the key and paste again.")
            continue
        result = check(key)
        if result == "refused":
            print("Google refused that key, so it was not saved. Copy it again, or create a new one on that page.")
            continue
        set_env("GEMINI_API_KEY", key)
        config.GEMINI_API_KEY = key
        print("Google accepted the key. Saved." if result == "ok" else "Saved, but it could not be checked with Google just now.")
        return
    print("Skipped. Without a key he can only do what works offline.")


def user_step(ask):
    while name := " ".join(ask.text("What should he call you? (Enter to skip)").split()):
        if re.fullmatch(r"[^\W\d_][\w .'-]{0,39}", name):
            set_env("JARVIS_USER_NAME", name)
            config.USER_NAME = name
            return
        print("Use letters, please.")


def run_module(name):
    """In its own process, on this console: each of these tools also runs by itself."""
    # WHY 0 and not NO_WINDOW: this only runs in your console window, and with NO_WINDOW you would not see what to read out loud
    return subprocess.run([sys.executable, "-m", name], creationflags=0).returncode


def mic_step(ask, run=run_module):
    if not ask.yes("Find the best microphone now? You read one sentence out loud, about 10 seconds."):
        return
    while run("jarvis.micpick") != 0:
        if not ask.yes("No microphone was chosen. Try again?", default=False):
            print("Skipped. Later:  .\\run.ps1 -Mode mic")
            return


def has_mic():
    try:
        return bool(micpick.input_devices())
    except Exception:
        return False


def enrol_step(ask, run=run_module, mic=has_mic):
    if not mic():
        print("Skipped: this PC has no microphone. Later:  .\\run.ps1 -Mode enrol")
        return
    print("He can learn your voice, so that the TV and other people cannot give him orders. You read 8 short sentences\n"
          "(about 2 minutes). The recordings stay on this PC. If more people should use him, answer n.")
    while ask.yes("Teach him your voice now?"):
        if run("jarvis.enrol") == 0:
            return
    print("Skipped, so he answers anyone. Later:  .\\run.ps1 -Mode enrol")


def check_groq(key):
    """"ok", "refused" or "unknown". Lists the models: nothing about you is sent."""
    import urllib.error
    import urllib.request
    if os.getenv("JARVIS_SKIP_MODEL_CHECK"):
        return "unknown"
    req = urllib.request.Request("https://api.groq.com/openai/v1/models",
                                 headers={"Authorization": f"Bearer {key}", "User-Agent": "jarvis-assistant"})
    try:
        urllib.request.urlopen(req, timeout=8).close()
        return "ok"
    except urllib.error.HTTPError as err:
        return "refused" if err.code in (401, 403) else "unknown"
    except OSError:
        return "unknown"


def groq_step(ask, check=check_groq, browse=webbrowser.open):
    print("A second brain for when Google is busy (optional). Groq is free and needs no bank card. What you say goes to\n"
          "Groq only when Gemini has failed.\n"
          f"  1. Open {GROQ_PAGE} and sign in.\n"
          "  2. Click 'Create API Key', give it any name, and copy it.\n"
          "  3. Come back here, right-click to paste, and press Enter. The key stays invisible.")
    while key := ask.secret("Paste the Groq key (Enter to skip):"):
        if not re.fullmatch(r"gsk_[\w-]+", key):
            print("That is not a Groq key: they start with gsk_. Copy it and paste again.")
            continue
        if check(key) == "refused":
            print("Groq refused that key, so it was not saved. Copy it again.")
            continue
        set_env("GROQ_API_KEY", key)
        config.GROQ_API_KEY = key
        print("Saved.")
        return
    print("Skipped. When Gemini fails he uses the model on this PC, if you have it.")


def wake_step(ask, run=run_module, mic=has_mic):
    if not mic():
        print("Skipped: this PC has no microphone. Later:  .\\run.ps1 -Mode wakeword")
        return
    print("He can learn how YOU say his wake word. You say it 30 times, then the TV plays for a few minutes while you\n"
          "stay quiet (about 12 minutes in all). Training is a separate free step, explained in WAKEWORD.md.")
    if ask.yes("Record now?", default=False):
        run("jarvis.wakemodel")


def name_step(ask):
    print(f"Your assistant is called {identity.name()}. You wake him by saying \"hey {identity.name()}\".")
    while wanted := ask.text("Another name? (Enter to keep it)"):
        name, warnings = identity.check(wanted)
        for warning in warnings:
            print(warning)
        if name and (not warnings or ask.yes(f"Use {name} anyway?", default=False)):
            identity.save(new_name=name)
            print(f"Done. Say \"hey {name}\" to wake him.")
            return


def voice_step(ask, say=None, choose=None):
    from . import livevoices, persona
    say, choose = say or persona.say, choose or persona.choose_voice
    for number, voice in enumerate(VOICES, 1):
        print(f"  {number}. {voice} ({livevoices.CORE[voice]})")
    if not config.GEMINI_API_KEY:
        print("(You can hear them once you have a key.)")
    while picked := ask.text(f"Which voice? 1-{len(VOICES)} (Enter to keep the one you have)"):
        if not picked.isdigit() or not 1 <= int(picked) <= len(VOICES):
            print(f"Type a number from 1 to {len(VOICES)}.")
            continue
        voice = VOICES[int(picked) - 1]
        if config.GEMINI_API_KEY and (problem := say(identity.name(), voice)):
            print(problem)
        if ask.yes(f"Use {voice}?"):
            problem = choose(voice)
            print(problem or f"{voice} it is. All 30 voices are in the app, under Settings.")
            if not problem:
                return


def steps():
    """(title, what you have now or "", the step)"""
    known = not identity.first_start()  # used before: his name and voice are not asked again
    return [
        ("Your free Gemini key", "saved" if config.GEMINI_API_KEY else "", key_step),
        ("Your name", config.USER_NAME, user_step),
        ("Your microphone", config.MIC_DEVICE or micpick.saved_choice() or "", mic_step),
        ("The assistant's name", identity.name() if known else "", name_step),
        ("The assistant's voice", (identity.voice() or config.LIVE_VOICE or "the standard voice") if known else "", voice_step),
        ("Learning your voice", "done" if config.SPEAKER_PRINT.exists() else "", enrol_step),
        # new steps go at the end, so a file of answers written for the steps above still fits
        ("A free backup brain (Groq)", "saved" if config.GROQ_API_KEY else "", groq_step),
        ("Your wake word", "recorded" if (config.DATA_DIR / "wake-train" / "positive").exists() else "", wake_step),
    ]


def guide(ask=None, again=False):
    ask = ask or Asker()
    todo = steps()  # decided before the first step writes anything
    print("\nA few questions. Enter skips a question, and you can change every answer later with:  .\\run.ps1 -Mode setup")
    for number, (title, have, step) in enumerate(todo, 1):
        print(f"\n-- {number}/{len(todo)} {title}" + (f": {have}" if have else ""))
        if have and not (again and ask.yes("Change it?", default=False)):
            continue
        try:
            step(ask)
        except Exception as err:  # one broken step must not cost you the others
            print(f"That step did not work ({type(err).__name__}). The rest goes on. Try it later:  .\\run.ps1 -Mode setup")
    identity.asked()  # so the app does not ask the same again
    return 0


# ---------- offline ----------
def hears_himself():
    """His offline voice says a sentence and his offline ears write it down: no microphone or speaker needed."""
    import numpy as np

    from . import stt, voices
    chunks = list(voices.load_piper().synthesize("What time is it in London?"))
    audio = np.concatenate([c.audio_int16_array for c in chunks]).astype(np.float32) / 32768
    rate = chunks[0].sample_rate
    audio = np.interp(np.arange(0, len(audio), rate / 16000), np.arange(len(audio)), audio).astype(np.float32)
    return "time" in stt.Transcriber().transcribe_plain(audio).lower()


def local_chat():
    from . import ollama_api
    start = getattr(ollama_api, "start", None)
    if start:
        start()
    return bool(re.search(r"\b(4|four)\b", ollama_api.answer("What is two plus two? Answer with one word."), re.I))


def offline_check(hears=hears_himself, chat=local_chat):
    from . import packs
    from .daily30 import block_network

    def works(part):
        try:
            return part()
        except Exception as err:
            print(f"  ({type(err).__name__}: {str(err)[:150]})")
            return False
    undo = block_network()
    try:
        good = works(hears)
        print("Offline hearing and voice: " + ("work." if good else "DO NOT WORK. Run .\\setup.ps1 again with the internet on."))
        if not packs.wants_offline():
            print("Offline chat: not installed. Without internet he still does simple PC commands and timers.\n"
                  f"  To add it (about {packs.offline_gb(packs.has_nvidia_gpu())} GB):  .\\setup.ps1 -Offline")
        elif works(chat):
            print("Offline chat: works.")
        else:
            good = False
            print("Offline chat: DOES NOT WORK. Open the Ollama app from the Start menu, then run .\\setup.ps1 -Offline again.")
    finally:
        undo()
    return 0 if good else 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    identity.filter_console()
    if "--offline-check" in argv:
        return offline_check()
    try:
        return guide(again="--again" in argv)
    except KeyboardInterrupt:
        print("\nStopped. What you answered so far is saved.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
