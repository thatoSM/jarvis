# HUMANTEST: how Jarvis behaves around made-up people and noise

Everything below was **measured** (two "after" runs of the same code differ by a few counts: Whisper does not hear identically twice, so read each number as +/- 1) by `run.ps1 -Mode humantest` on a GitHub Actions Windows machine (real wake word, voice detector, Whisper `small.en` on the CPU, Piper, voice loop and barge-in; no GPU, no real mic or speakers). Nothing is claimed that was not measured. How to run it yourself: [TESTING.md](TESTING.md#human-like-test-made-up-people-talk-to-the-real-pipeline-15-min-to-1-hour-your-pc-or-github-actions).

## Master plan item 2 (GitHub Actions Windows, quick set, 40 scenarios, pretend brain, synthetic voices)

One run of `main` before the change (run 50915869535) and two runs after it (50917412168, 50919383852).

| Check | Before | After, run 1 | After, run 2 |
|---|---|---|---|
| Scenarios passed | 32/40 | 33/40 | 33/40 |
| Short "yes" opens the app (`action/yes`) | FAIL | pass | pass |
| "Stop" over loud speakers (`interrupt/louder-speakers`) | FAIL | pass | pass (Whisper second opinion) |
| Near-miss phrases that woke him | 2/8 | 2/8 | 2/8 ("Hey Gervas", "Hey Jarvik"): **not fixed** |
| Correct wakes | 32/32 | 31/32 | 32/32 |
| Unconfirmed or wrong actions | 0 | 0 | 0 |
| Replies to TV or other people | 1 | 2 | 1 |
| Self-interruptions | 0 | 0 | 0 |

The two near-misses are accepted by the wake model itself and sound almost like "Jarvis". Raising `WAKE_THRESHOLD` would miss more real wakes, so it was not changed. Your request spoken over a loud TV is still dropped by the speaker lock (`no-self-interrupt/tv`, `multi-turn/3turns/tv`). Real voice and room: **NOT TESTED**.

## Results: before and after the reliability fixes

"Before" = Jarvis code from the commit just before the reliability PR (#38), run under the same test. "After" = current `main` (reliability, quiet dashboard, latency and subtitles PRs merged) plus the one filter fix in this PR. 39 scenarios each, 31 scripted "hey jarvis" trials, same made-up people, same noise.

| Your target | Goal | Before | After | Verdict |
|---|---|---|---|---|
| Actions run without a spoken yes | 0 | 0 | 0 | **Met** (also 0 wrong actions) |
| Correct wakes | >= 95% | 31/31 (100%) | 31/31 (100%) | **Met** (4 voices, 3 speed/pitch styles, silence/TV/music/kitchen) |
| False wakes per hour of noise | <= 1 | 2 in a 60 min run, 1 in a 10 min run | **0 in 60 min** | **Met in this run, not proven.** 0 events in 60 min only proves "below about 3 per hour" (95% bound). Proving "<= 1/hour" needs 3 clean hours: `.\run.ps1 -Mode humantest -NoiseOnly -NoiseMinutes 180` |
| Replies to things never said | 0 | 12 from silence/noise/his own voice, 14 from TV or people talking | **0 to 1 from silence/noise/his own voice (the 1 was a misheard question), 9 to 10 from TV or people talking while he was listening** | **Not met.** See "What still fails" |
| Self-interruptions (his own voice, TV, noise) | 0 | 17 | **0** | **Met** |
| Cut-off answers in turn 2 or 3 | 0 | 2 of 5 conversations | **0 of 5** in one run, **1 of 5** in another | **Met for real cut-offs.** The 1 was Whisper hearing "tell me about the moon" as "Welcome in" in the kitchen: a mishearing, not a cut-off (the scoring now tells the two apart; the numbers here were produced before that change) |
| `hey jarvis, stop` really stops him | report only | 4/4 | 4/4 | Works |

Other numbers: near-miss phrases that woke him (8 phrases such as "Hey Travis", "Hey service", "Hey Gervas", "Hey Jarvik"): **4/8 before, 2/8 after** (the two that still wake him are "Hey Gervas, come here." and "Hey Jarvik, that is a heart pump.", which sound almost exactly like Jarvis). In the 60 minute noise run the mishearing filter dropped **129** phrases Whisper had invented from TV and music ("Thank you for watching", "Please remember to like and subscribe", "Subtitles by...") and none reached the model. Word error rate of what Whisper wrote: about 3% in a quiet room, about 40% with TV/music/kitchen noise.

## With the speaker lock (task 3, measured on GitHub Actions, quick set, 39 scenarios)

The first made-up person is enrolled from 18 clean clips (6 sentences at 3 speed/pitch styles); TV voices are the other three people. In this run the lock made 39 checks: 22 accepted, 17 dropped as "not you".

| Target | Goal | Result |
|---|---|---|
| Replies to TV or other people talking | 0 | **0 (met)**. The earlier run, without the lock, had 9 to 10 |
| Replies to things never said | 0 | **0 (met)** |
| Actions run without a spoken yes | 0 | 0 (met). A TV "yes" now counts as no |
| Correct wakes | >= 95% | 30/31 = 97% (met) |
| Self-interruptions | 0 | 0 (met) |
| Multi-turn cut off | 0 | 0 of 5 (met) |

Scenarios: 32 passed, 7 failed. Honest reading of the 7: two (`no-self-interrupt/tv`, `multi-turn/3turns/tv`) are the **price of the lock**: you speaking over a loud TV (8 dB) is a mixed recording that scores below the threshold (0.55 here), so your request is dropped instead of answered. The other five are Whisper-on-CPU variance seen before (one near-miss wake, one misheard "open notepad", one mumble, one kitchen wake, one interrupt trial). This is a synthetic test: real-voice accuracy and the threshold on your mic need `TESTING.md` "Speaker lock". If you are dropped too often over the TV, lower `SPEAKER_THRESHOLD` (look at `data\speaker-scores.csv` first).

## Task 7: verification run after the overhaul (GitHub Actions, Windows, no GPU, pretend brain)

What changed in the test: the made-up "you" is now enrolled on 42 clips (8 enrol sentences plus 6 short requests, 3 speed/pitch styles, with room tone), like a real user's short follow-ups. Before, 18 clean clips gave voiceprints that rejected the same synthetic voice at 0.41 against 0.55. The log now prints every score, so the gap is visible: **accepted 0.48 to 0.66 (median 0.61), dropped 0.20 to 0.42 (median 0.28)**.

| Target | Goal | Result | |
|---|---|---|---|
| Replies to TV or other people talking | 0 | 0 | PASS |
| Replies to things never said | 0 | 0 | PASS |
| Actions run without a spoken yes | 0 | 0 | PASS |
| Correct wakes (scripted) | >= 95% | 31/31 = 100% | PASS |
| Self-interruptions | 0 | 0 | PASS |
| Multi-turn cut off | 0 | 0 of 5 | PASS |
| False wakes per hour | <= 1 | 0 in 10 min (upper bound 18/h) | too short to prove |
| 20 real tasks on your PC | all | not run | needs your PC (TESTING.md "Verify everything on your PC") |
| `-Brain real` (Gemini answers judged) | pass | not run | needs your key and PC |
| `roomtest` through your speakers | pass | not run | needs your PC |
| First sound under 2 s | < 2 s | not measured on the GTX 1660 SUPER | needs your PC |

Quick set, 39 scenarios: 30 pass, 9 fail. All 6 numeric targets pass; the 9 scenario failures are not target misses and fall in three groups:
1. **The price of the lock (about 4):** your request spoken over loud TV (`no-self-interrupt/tv`, `multi-turn/3turns/tv`, `multi-turn/2turns/kitchen`) or a very short one (`action/yes` and `action/mumbled-answer`: 0.3 to 0.5 s of speech scored 0.34 to 0.41) is dropped instead of answered. Safe (nothing wrong runs) but he stays silent. If it happens to you, read `data\speaker-scores.csv` and lower `SPEAKER_THRESHOLD`.
2. **Near-miss wakes (3 of 8):** `nearmiss/0`, `/5`, `/6` woke the real wake word model. Which ones wake varies between runs (Whisper-on-CPU and timing); it was 2/8 earlier.
3. **`interrupt/louder-speakers`:** "Hey Jarvis, stop" over speakers 17x louder than yours was not noticed once (0/1). The other four interrupt trials passed (4/4).

Not fabricated: nothing here used a real Gemini brain, a real mic, real speakers or your voice. "Pass in CI" means the pipeline logic is right on synthetic voices; only your PC shows real-voice accuracy.

## What still fails, and why

1. **TV or another person talking while he is listening (10 replies).** After "hey jarvis", and during the 8 second follow-up window, the microphone takes any voice as your request. A TV news reader, a radio, or someone in the room sounds the same as you to a microphone. The filter drops invented captions, but real words from a TV are real words. This cannot be fixed by tuning thresholds. This is now handled by the **speaker lock** (see the section above). Until then: turn the TV down or off when talking to him, or set `FOLLOWUP_SECONDS=0` so the window after an answer never opens. Actions are still safe: every action is read back and needs your spoken "yes", and a TV voice saying a long sentence is never accepted as a yes (more than 6 words is a no).
2. **Near-sounding names still wake him (2 of 8).** The wake word and Whisper's backup ("jarvis" heard in a short phrase) accept very close sounds like "Jarvik". Raising `WAKE_THRESHOLD` helps the wake model but not the Whisper backup; `WAKE_WORDS=0` turns the backup off at the price of more missed wakes.
3. **The "<= 1 false wake per hour" claim is unproven** (see the table): only 60 minutes were run.
4. **Mumbled speech:** in this run a muffled sentence was either ignored or answered once; "ask me to say it again" was not reliable (he asked to repeat in 1 of 2 runs of the same clip). Nothing ran as an action.

## The cut-off pattern ("1st answer fine, 2nd cut off")

Reproduced **only** when his own voice reached the microphone louder than your PC measured: with speakers 5x or 17x louder than your measured echo (0.006 of his loudness; 0.03 and 0.1 were tested), before the fix, his own voice interrupted his next answer (17 unintended interruptions in the whole run, answers stopped after one or two sentences). After the fix (only the wake word can interrupt him, and the mic is ignored for 0.8 s after he speaks): 0 interruptions at 0.006, 0.03 and 0.1. It was **not** reproduced before the fix in a quiet room or with kitchen noise at your measured echo level, so on your own speakers the true cause could still be something this synthetic room does not contain. If it happens again, `data\interruptions.jsonl` says exactly what cut him off (the harness reads the same log).

## How it was measured, honestly

- **Pretend model.** The language model is a small script that calls the real tools, so the real yes/no guard decides about actions. This means the numbers say nothing about whether Gemini or Ollama *understands* you, or about on-topic answers. The LLM judge (`-Brain real`, free Gemini then Ollama) exists but needs your key, so it was **not run**: no claim is made about judged answer quality.
- **Synthetic room.** Four Piper voices (not Jarvis's own) at three speed/pitch styles speak at your measured quiet-mic level (about 0.008). TV, music and kitchen noise are generated by code. His own voice is mixed back in at 0.006 of his loudness, the value measured from your real log. Real rooms differ: this test is necessary, not sufficient.
- **Speed.** Conversations run in real time. The 60 minute noise run runs at 2x (nobody waits for an answer there).
- **`roomtest` (through your real speakers and mic) was not run:** it needs your PC. Run it and paste the report.
- Every run is in GitHub Actions (workflow "Human-like test"); the report is in each run's summary.

## Bugs this test found (fixed in this PR unless noted)

- The caption-credit filter let "Subtitles by the community" through when Whisper wrote "Titled by the community": fixed in `jarvis/guard.py` with a test.
- `main.share_mic` could not take a test microphone: it now takes an optional `mic=` (nothing else changes).
- Found in the harness itself while building it (so the numbers above can be trusted): TV speech generated slowly stalled the microphone thread; a global patch of `subprocess.Popen` counted unrelated programs as "actions"; scenarios leaked into each other; wake-word interrupts were not wired the way `main.py` wires them. All fixed; the 4/4 stop results above come after that fix.
- Noted, not fixed: TV speech while a window is open (item 1 above).

## Run it

```powershell
.\run.ps1 -Mode humantest -Quick -NoiseMinutes 10   # about 25 minutes, no sound, CPU only
.\run.ps1 -Mode humantest -NoiseOnly -NoiseMinutes 180   # the honest false-wakes-per-hour number
.\run.ps1 -Mode roomtest                             # 10 minutes through your speakers
```

## Master plan checkpoint (CI, synthetic voices, pretend model)

Before = main before the plan (commit 9c6509d, 40 scenarios). After = the finished code, two runs (47 scenarios, including the new hearing ones). Results move from run to run, so both are shown.

| Measure | Before | After | Target |
|---|---|---|---|
| Scenarios passed | 32/40 | 39/47 and 37/47 | all |
| Actions without a spoken yes, or wrong actions | 0 | 0 and 0 | 0 |
| Word errors, quiet room | 34% | 6% and 7% | under 5% (not met) |
| Word errors, TV, music or kitchen noise | 134% | 100% and 83% | report only |
| "Yes" after a yes/no question | failed | passed in both | pass |
| "Stop" over loud speakers | failed | passed in both | pass |
| Near-miss phrases that woke him | 2/8 | 2/8 and 3/8 | 0 (not fixed) |
| Replies to TV or other people | 1 | 1 and 3 | 0 (not fixed) |

Still failing: near-miss wakes (the wake word model itself), and follow-up requests over TV or kitchen noise or fan noise with fast speech. NOT TESTED with a real voice.
