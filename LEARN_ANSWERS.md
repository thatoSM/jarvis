# LEARN_ANSWERS.md

Open this **after** you tried each exercise in `LEARN.md`. If your answer differs, re-read the section, not just this file.

**1.** `FRAME` is 512 samples and `SAMPLE_RATE` is 16,000 per second, so 512 / 16000 = 0.032 s = **32 ms**. `SharedMic.opened` stays **1** for the whole session: the device is opened once and never reopened. The tests check it because reopening on Windows can lose the first moments of audio, which was the original bug.

**2.** Anything between the TV's 0.55 and your lowest wake of 0.60 is a narrow gap, so about **0.58 to 0.60** is the idea, but it is risky: `WAKE_THRESHOLD` is checked on two blocks in a row, and your own quiet "hey jarvis" can score under it, so he would sometimes ignore you. The comment on the line shows the scores from the real PC (0.33 to 0.94): at 0.50 he already misses a few. The honest answer is "change it a little, look at `data/wake-triggers.csv`, and decide from the numbers". The streak rule (`WAKE_FRAMES`) is a second, safer knob for the TV spike.

**3.** With 0.8 s: a 0.5 s pause makes `quiet` reach 0.5, then a voiced frame resets it to 0, so "open notepad" is one request. A 1 s pause makes `quiet` pass 0.8, so recording ends after "open" and Jarvis answers half a sentence. For a slow talker pick a longer `ENDPOINT_SILENCE` (such as 1.0). The cost is a longer wait after every question.

**4.** `segments = list(segments)` in `transcribe_checked` turns the generator into a list, and `guard.judge` joins the kept ones with `" ".join(...)`. With `condition_on_previous_text=False` each chunk is judged on its own audio. With True, one wrong word is fed to the next chunk as context and the mistake can repeat or snowball, which for short commands is useless risk.

**5.** (a) `hallucination`: it is on the phantom list, even if Whisper is confident. (b) `ok`: "thank you for the tea" is not the whole phantom phrase and contains none of the fragments. (c) `hallucination`: a lone "you" is in `HALLUCINATION_PHRASES` because Whisper invents it from noise.

**6.** Normally `REPLYING` → `FOLLOWUP` (the follow-up window opens, `reply finished`), or → `IDLE` if the follow-up window is off or there was no answer. If you interrupt: `REPLYING` → `LISTENING` (reason `barge-in`), no wake word needed, and `self.prefix` holds the words that interrupted him. Look at the last lines of `_record_and_answer`.

**7.** `is_yes("yes please do it")` is **True** (4 words, a yes word, no no-word). `is_yes("yes, actually no")` is **False**: any NO word wins. `is_yes("sure sure sure sure sure sure sure")` is **False**: 7 words is more than `MAX_ANSWER_WORDS` (6), because a long ramble is not an answer to "yes or no?". Failing safe (no action) is the design.

**8.** The result is `(['It is 3.14 now.'], ' Next one is half wri')`. The first list (finished sentences) goes to the voice now. The second string is the unfinished rest and waits for more text, which is how the voice starts early without cutting a sentence in half. The "3.14" was not split because no space follows its dot.

**9.** Typically on a CPU the Whisper part (`WHISPER_MODEL`, default `small.en`) is the biggest, then the wait for silence. Settings: `WHISPER_MODEL=base.en` makes transcription faster but mishears more; `ENDPOINT_SILENCE=0.6` shortens the wait but may cut a slow talker off. `latency.py` records every turn so you can compare before and after with `.\run.ps1 -Mode latency`.

**Final exercise.** There is no single answer. Good pairs: "wakes by mistake" → `WAKE_THRESHOLD`; "answers too slow" → `WHISPER_MODEL` or `ENDPOINT_SILENCE`; "cuts me off" → `ENDPOINT_SILENCE`; "captions too faint" → `CAPTION_LOW_CONF`. After the change, `.\run.ps1 -Mode tests` should still pass (offline tests do not depend on these values), but only your voice can tell if it feels better.
