r"""Gemini Live voices: the list, a command that plays a short sample of each, and one that saves your choice to .env.

  .\run.ps1 -Mode voices                      plays all 30 core voices (about 3 minutes; -Gender female / male; -Voice Kore,Puck for some)
  .\run.ps1 -Mode setvoice -Voice Kore        writes LIVE_VOICE=Kore into .env (the voice stays as it is until you do this)

Names and genders are from Google's Live API docs (https://firebase.google.com/docs/ai-logic/live-api/configuration).
The 40 'extended' voices only work with gemini-4-live; they are played with -Extended."""
import asyncio
import re
import sys
from pathlib import Path

from . import config, genai_client

CORE = {
    "Achernar": "female", "Achird": "male", "Algenib": "male", "Algieba": "male", "Alnilam": "male", "Aoede": "female",
    "Autonoe": "female", "Callirrhoe": "female", "Charon": "male", "Despina": "female", "Enceladus": "male", "Erinome": "female",
    "Fenrir": "male", "Gacrux": "female", "Iapetus": "male", "Kore": "female", "Laomedeia": "female", "Leda": "female",
    "Orus": "male", "Puck": "male", "Pulcherrima": "female", "Rasalgethi": "male", "Sadachbia": "male", "Sadaltager": "male",
    "Schedar": "male", "Sulafat": "female", "Umbriel": "male", "Vindemiatrix": "female", "Zephyr": "female", "Zubenelgenubi": "male",
}
EXTENDED = ("Bodi Lumi Sola Varo Koda Nika Tavi Zeno Kira Ludo Mako Rina Brio Jori Rami Veda Enzo Riko Sami Zali Gero Neno Olin Tari "
            "Daro Fola Hali Milo Arlo Cleo Finn Lora Enya Jett Knox Nyla Cruz Elio Tova Zuri").split()  # gemini-4-live only; gender not listed per name here
SAMPLE_SECONDS = 12.0  # a sample that has not finished by now is skipped
RECV_RATE = 24000


def canonical(name):
    """'kore' -> 'Kore'; None when it is not a known voice (core or extended)."""
    if not name:
        return None
    for known in list(CORE) + EXTENDED:
        if known.lower() == name.strip().lower():
            return known
    return None


def speech_config(types, voice):
    """The SDK object that picks the voice (None = leave Gemini's default voice alone)."""
    name = canonical(voice)
    if name is None:
        return None
    return types.SpeechConfig(voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=name)))


def pick(gender="", names="", extended=False):
    """Which voices to play. `names` = comma list; `gender` = male/female (core voices only)."""
    if names:
        wanted = [canonical(n) for n in names.split(",") if n.strip()]
        bad = [n for n, w in zip(names.split(","), wanted) if w is None]
        if bad:
            raise ValueError(f"Unknown voice name(s): {', '.join(b.strip() for b in bad)}")
        return wanted
    voices = [v for v, g in CORE.items() if not gender or g == gender.lower()]
    return voices + (EXTENDED if extended and not gender else [])


def sentence(name):
    return f"Hello, my name is {name}. I can help with your PC and your studies. How do I sound?"


async def sample_pcm(client, types, model, voice, timeout=SAMPLE_SECONDS, text=""):
    """Ask Gemini Live to say one sentence in `voice`; returns the 24 kHz 16-bit PCM bytes."""
    cfg = types.LiveConnectConfig(response_modalities=["AUDIO"], speech_config=speech_config(types, voice))
    chunks = []
    async with client.aio.live.connect(model=model, config=cfg) as session:
        text = f"Say exactly this sentence in your own voice and nothing else: {text or sentence(voice)}"
        try:
            await session.send_realtime_input(text=text)
        except Exception:  # older models only take text as a client turn
            await session.send_client_content(turns=types.Content(role="user", parts=[types.Part(text=text)]), turn_complete=True)

        async def read():
            async for msg in session.receive():
                if getattr(msg, "data", None):
                    chunks.append(msg.data)
                sc = getattr(msg, "server_content", None)
                if sc is not None and getattr(sc, "turn_complete", False):
                    return

        await asyncio.wait_for(read(), timeout)
    return b"".join(chunks)


def play(pcm):
    import sounddevice as sd
    import numpy as np
    sd.play(np.frombuffer(pcm, dtype=np.int16), RECV_RATE)
    sd.wait()


def run(gender="", names="", extended=False, out=print, sampler=None, player=play):
    """Play the samples one after another. `sampler`/`player` are replaced in tests. Returns the voices that played."""
    voices = pick(gender, names, extended)
    if sampler is None:
        from google import genai
        from google.genai import types
        client = genai_client.live_client(genai, types)
        model = config.LIVE_MODELS[0]

        def sampler(voice):
            return asyncio.run(sample_pcm(client, types, model, voice))
    played = []
    out(f"Playing {len(voices)} voice samples. Note the names you like, then run:  .\\run.ps1 -Mode setvoice -Voice <Name>")
    for i, voice in enumerate(voices, 1):
        label = CORE.get(voice, "extended")
        out(f"[{i}/{len(voices)}] {voice} ({label})")
        try:
            pcm = sampler(voice)
        except Exception as err:
            out(f"      skipped ({type(err).__name__}: {str(err)[:100]})")
            continue
        if not pcm:
            out("      skipped (no audio came back)")
            continue
        player(pcm)
        played.append(voice)
    out(f"Done. Your current voice is {config.LIVE_VOICE or 'Gemini default (unchanged)'}.")
    return played


def set_voice(voice, env_path=None):
    """Write LIVE_VOICE=<voice> into .env (replacing an old LIVE_VOICE line). Returns the canonical name."""
    name = canonical(voice)
    if name is None:
        raise ValueError(f"'{voice}' is not a Live voice. Run:  .\\run.ps1 -Mode voices   to hear the list.")
    path = Path(env_path or config.ROOT / ".env")
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [ln for ln in lines if not re.match(r"\s*LIVE_VOICE\s*=", ln)]
    lines.append(f"LIVE_VOICE={name}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return name


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="jarvis.livevoices")
    ap.add_argument("--set", dest="set_name", help="save this voice to .env")
    ap.add_argument("--gender", default="", choices=["", "male", "female"])
    ap.add_argument("--voice", default="", help="comma list, e.g. Kore,Puck")
    ap.add_argument("--extended", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.set_name:
            print(f"Saved LIVE_VOICE={set_voice(args.set_name)} in .env. Restart Jarvis to use it.")
            return 0
        if not config.GEMINI_API_KEY:
            sys.exit("GEMINI_API_KEY is empty in .env.")
        run(args.gender, args.voice, args.extended)
        return 0
    except ValueError as err:
        sys.exit(str(err))


if __name__ == "__main__":
    sys.exit(main())
