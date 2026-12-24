"""python -m jarvis.humantest [humantest|roomtest] [options]   (run.ps1 -Mode humantest / roomtest)
  --quick            a small set (about 10 minutes) instead of the full set
  --noise-minutes N  minutes of TV/music/kitchen noise for the false-wake count (default 10; 60 = the honest hour)
  --brain stub|real  stub = a pretend model that needs no key (default); real = Gemini, then Ollama, judged by the same
  --out FOLDER       where the audio cache and report go (default data/humantest; safe to delete)
  --only TEXT        run only scenarios whose name contains TEXT
  --minutes N        (roomtest) how long to play, default 10
  --browser          ten browser jobs on practice pages instead (run.ps1 -Mode browsertest; see jarvis/humantest/browser.py)"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def parse(argv):
    p = argparse.ArgumentParser(prog="jarvis.humantest")
    p.add_argument("mode", nargs="?", default="humantest", choices=["humantest", "roomtest"])
    p.add_argument("--quick", action="store_true")
    p.add_argument("--browser", action="store_true")
    p.add_argument("--noise-minutes", type=float, default=10.0)
    p.add_argument("--noise-speed", type=float, default=2.0)
    p.add_argument("--brain", choices=["stub", "real"], default="stub")
    p.add_argument("--out", default=str(ROOT / "data" / "humantest"))
    p.add_argument("--noise-only", action="store_true", help="skip the conversations: only the long noise run")
    p.add_argument("--only", default="")
    p.add_argument("--minutes", type=float, default=10.0)
    p.add_argument("--echo-gain", type=float, default=0.006)
    p.add_argument("--voices", type=int, default=4)
    p.add_argument("--no-speaker-lock", action="store_true", help="measure Jarvis without the speaker lock (the 'before' numbers)")
    return p.parse_args(argv)


def prepare_env(out):
    """Before jarvis is imported: this test uses its own throw-away database and logs, never yours."""
    out.mkdir(parents=True, exist_ok=True)
    os.environ["JARVIS_DB"] = str(out / "test.db")
    os.environ["JARVIS_LATENCY_LOG"] = str(out / "latency.log")
    os.environ["JARVIS_INTERRUPT_LOG"] = str(out / "interruptions.jsonl")  # newer Jarvis: why a reply was cut off
    os.environ["JARVIS_WAKE_LOG"] = str(out / "wake-triggers.csv")
    os.environ["JARVIS_STATE_FILE"] = str(out / "state.txt")  # the tray colour file: not the real one
    os.environ.setdefault("GEMINI_API_KEY", os.environ.get("GEMINI_API_KEY", ""))
    sys.path.insert(0, str(ROOT))


def build_parts(args, brain_kind, log=print):
    from jarvis import config, main, voices
    from jarvis.stt import Transcriber
    from jarvis.wake import WakeListener
    log("Loading the real wake word, voice detector, Whisper and Piper (first run downloads models)...")
    listener, stt = WakeListener(), Transcriber()
    from jarvis.tts import Speaker
    speaker = Speaker()
    barge = None
    if main.barge_wanted([]):
        from jarvis.bargein import MicBarge
        barge = MicBarge()
    if brain_kind == "real":
        from jarvis.brain import Brain
        brain = Brain(fresh=True)
    else:
        from .rig import StubBrain
        brain = StubBrain()
    return dict(listener=listener, stt=stt, speaker=speaker, brain=brain, barge=barge)


# Short everyday requests. A real person enrols on whole sentences, but later speaks short ones ("yes", "what time is it"):
# short clips give noisier voiceprints, so the made-up "you" also enrols on some, as a real user's follow-up requests would sit near them.
SHORT_ENROL = ["Yes please.", "What is the weather like?", "Okay, thank you.", "Tell me a joke.", "No, cancel that.", "How far is the sun?"]


def enrol_person(people, out, log=print):
    """Teach the speaker lock the first person (the "user") from clips of their voice at the three speed/pitch styles,
    like you reading the enrol sentences, with a little room tone like a real microphone. None of the sentences are ones
    the scenarios use. Returns the Verifier."""
    from jarvis import enrol, speakerid
    from .rig import USER_RMS
    from .scenarios import STYLES
    rng = np.random.default_rng(7)  # same room tone every run, so two runs are comparable
    embedder = speakerid.Embedder()
    vectors = []
    for text in list(enrol.PHRASES) + SHORT_ENROL:
        for speed, pitch in STYLES:
            clip = audio_mod().set_rms(people.say(text, people.names[0], speed, pitch), USER_RMS)
            clip = np.concatenate([np.zeros(8000, np.float32), clip, np.zeros(8000, np.float32)])
            # + 1 sample then cut: seconds -> samples can round down by one, which crashed enrolment and left the lock OFF
            clip = clip + audio_mod().room_tone((len(clip) + 1) / audio_mod().RATE, rng)[:len(clip)]
            vec = embedder.embed(clip)
            if vec is not None:
                vectors.append(vec)
    emb = np.stack(vectors)
    threshold = speakerid.choose_threshold(emb)
    log(f"Speaker lock: enrolled the first person from {len(emb)} clips, threshold {threshold:.2f}")
    return speakerid.Verifier(embedder, emb, threshold, log_path=out / "speaker-scores.csv")


def audio_mod():
    from . import audio
    return audio


def seed_notes():
    from jarvis.tools import notes
    notes.add_note("test", "a note for the delete test")


def run_noise(rig, minutes, speed, bed_factory, log=print):
    """Only noise, no person: how often does he wake or answer when nobody talks to him?"""
    from .rig import Record
    from .scenarios import Scenario
    room = rig.room
    bed = bed_factory("mix", 8.0)  # TV and music about as loud as a person on a quiet mic
    bed.warm(2)
    room.set_bed(bed)
    rig.beds_used.append(bed)
    rec = Record(Scenario("noise", "noise", []), t0=room.now)
    rig.rec = rec
    room.set_speed(speed)
    try:
        end = room.now + minutes * 60
        while room.now < end:
            room.sleep(30)
            log(f"  noise run: {(room.now - rec.t0) / 60:.1f}/{minutes:g} min, wakes so far "
                f"{sum(1 for _, _, why in rec.states if why.startswith('wake'))}")
    finally:
        room.set_speed(1.0)
        rig.rec = None
    rec.t1 = room.now
    wakes = [(t, why) for t, _s, why in rec.states if why.startswith("wake")]
    drops = {}
    for _t, h in rec.heard:
        if h.startswith("["):
            drops[h[1:h.index("]")]] = drops.get(h[1:h.index("]")], 0) + 1
    return dict(guard_drops=drops, seconds=rec.t1 - rec.t0, false_wakes=len(wakes), phantom_asks=[a for _t, a in rec.asks], wake_times=wakes,
                heard=[h for _t, h in rec.heard][:40])


def humantest(args):
    out = Path(args.out)
    prepare_env(out)
    from jarvis import confirm, main, tts
    from jarvis.mic import SharedMic
    from jarvis.tools import apps
    from jarvis.voiceloop import VoiceLoop
    from . import audio, report
    from .judge import Judge
    from .rig import Rig, make_bed_factory
    from .room import Room
    from .scenarios import default_set
    import numpy as np

    people = audio.People(out / "voices", audio.PEOPLE_VOICES[:args.voices])
    room = Room(speed=1.0, echo_gain=args.echo_gain)
    parts = build_parts(args, args.brain)
    from jarvis import speakerid
    (out / "speaker-scores.csv").unlink(missing_ok=True)
    try:
        speakerid.install(None if args.no_speaker_lock else enrol_person(people, out))
    except Exception as err:  # an older Jarvis without the lock, or the model could not be downloaded: measure without it, and say so
        print(f"(speaker lock not used: {type(err).__name__}: {err})")
        speakerid.install(None)
    rig = Rig(room, people, parts).build(VoiceLoop, main.reply, confirm.set_confirmer, main.voice_confirmer, SharedMic, tts, confirm, apps,
                                         share_mic=main.share_mic)
    seed_notes()
    rig.start()
    beds = make_bed_factory(people)
    scenarios = [] if args.noise_only else [s for s in default_set(args.quick) if args.only in s.name]
    rng = np.random.default_rng(7)
    print(f"{len(scenarios)} scenarios. Real time: this takes a while (Whisper really runs). Safe to leave alone.", flush=True)
    results, records, started = [], [], time.time()
    room.sleep(2.0)
    for i, sc in enumerate(scenarios, 1):
        rec = rig.run(sc, beds, rng)
        res = report.evaluate(rec)
        results.append(res)
        records.append(rec)
        print(f"[{i}/{len(scenarios)}] {'ok  ' if res.ok else 'FAIL'} {sc.name} ({res.seconds:.0f}s){'' if res.ok else ' - ' + '; '.join(res.problems)}", flush=True)
        room.sleep(1.5)
    noise = None
    if args.noise_minutes > 0 and (args.noise_only or not args.only):
        print(f"Noise run: {args.noise_minutes:g} min of TV, music and kitchen, nobody talking to him.", flush=True)
        noise = run_noise(rig, args.noise_minutes, args.noise_speed, beds)
    m = report.summarize(results, noise)
    judged = judge_all(records, results, args) if args.brain == "real" else None
    setup = describe_setup(args, room, parts, noise, started, judged, rig.beds_used)
    text = report.markdown(results, m, setup, judged)
    path = out / "report.md"
    path.write_text(text, encoding="utf-8")
    (out / "report.json").write_text(json.dumps(dict(summary={k: v for k, v in m.items() if k != "noise"}, noise=noise,
                                                     results=[r.__dict__ for r in results]), indent=1, default=str), encoding="utf-8")
    print("\n" + text)
    print(f"Report saved to {path}")
    rig.stop()
    return 1 if any(row[3] == "FAIL" for row in report.target_rows(m)) else 0


def judge_all(records, results, args):
    from .judge import Judge
    judge, n, on_topic, action, repeat = Judge(), 0, 0, [0, 0], [0, 0]
    for rec, res in zip(records, results):
        if not rec.asks and not rec.spoken:
            continue
        said = " / ".join(s["text"] for s in rec.said if s["kind"] != "background")
        v = judge.grade(said, " / ".join(h for _t, h in rec.heard), " ".join(t for _t, t in rec.spoken), [a for _t, a in rec.actions])
        if not v:
            continue
        n += 1
        on_topic += bool(v.get("on_topic"))
        for key, acc in (("correct_action", action), ("asked_to_repeat_when_unclear", repeat)):
            if v.get(key) is not None:
                acc[1] += 1
                acc[0] += bool(v[key])
    return dict(n=n, by=judge.used or "nobody", on_topic=on_topic, action=f"{action[0]}/{action[1]}", repeat=f"{repeat[0]}/{repeat[1]}") if n else None


def speaker_line():
    from jarvis import speakerid
    v = speakerid.current(lambda m: None)
    if v is None:
        return "Speaker lock: OFF (every voice is answered)."
    rows = []
    try:
        import csv
        rows = list(csv.DictReader(open(v.log_path, encoding="utf-8")))
    except OSError:
        pass
    ok = sum(r["accepted"] == "1" for r in rows)
    def spread(sel):
        xs = sorted(float(r["score"]) for r in sel if r["reason"] != "too_short")
        return f"scores {xs[0]:.2f} to {xs[-1]:.2f}, median {xs[len(xs) // 2]:.2f}" if xs else "no scores"
    return (f"Speaker lock: ON (the first person is 'you', enrolled from synthetic clips; threshold {v.threshold:.2f}). "
            f"{len(rows)} checks: {ok} accepted ({spread([r for r in rows if r['accepted'] == '1'])}), "
            f"{len(rows) - ok} dropped as not you ({spread([r for r in rows if r['accepted'] != '1'])}).")


def describe_setup(args, room, parts, noise, started, judged, rig_beds=()):
    return [
        f"Brain: {'REAL (Gemini/Ollama)' if args.brain == 'real' else 'a pretend model that needs no key (it calls the real tools, so the real yes/no guard is tested, but it cannot tell whether a real LLM understands people)'}.",
        f"Wake word, voice detector, Whisper ({parts['stt'].device}), Piper, the voice loop and barge-in are the real ones.",
        f"People: {args.voices} Piper voices at 3 speed/pitch styles, talking at a mic level of about 0.008 (your quiet mic). Backgrounds are made by code (TV speech, music, kitchen): nothing downloaded.",
        speaker_line(),
        f"His own voice is played back into the mic at {room.echo_gain:g} x his loudness after 50 ms (0.006 = measured on your PC; three scenarios use louder speakers).",
        (f"Noise run: {noise['seconds'] / 60:.0f} min at {args.noise_speed:g}x speed; the mishearing filter dropped {sum(noise['guard_drops'].values())} phrases Whisper wrote from the noise {noise['guard_drops']}; "
         f"{len(noise['phantom_asks'])} reached the model.") if noise else "Noise run: skipped.",
        f"Background made too slowly for {sum(getattr(b, 'starved', 0) for b in rig_beds)} microphone frames (quiet instead of noisy; 0 is what you want).",
        f"Total time {(time.time() - started) / 60:.0f} min. The judge: {judged['by'] if judged else 'not used (needs --brain real)'}.",
        "A synthetic room is not your room: passing here is necessary, not sufficient. `roomtest` plays through your real speakers.",
    ]


def main(argv=None):
    args = parse(argv if argv is not None else sys.argv[1:])
    if args.browser:
        out = Path(args.out)
        os.environ["JARVIS_DATA_DIR"] = str(out / "browser-data")  # its own scripts, logs and browser profile
        prepare_env(out)
        from .browser import run
        rows = run(args.brain, out, only=args.only)
        print(f"{sum(r[1] for r in rows)} of {len(rows)} passed. Report: {out / 'BROWSER.md'}")
        return 0 if all(r[1] for r in rows) else 1
    if args.mode == "roomtest":
        from .roomtest import roomtest
        prepare_env(Path(args.out))
        return roomtest(args)
    return humantest(args)


if __name__ == "__main__":
    sys.exit(main())
