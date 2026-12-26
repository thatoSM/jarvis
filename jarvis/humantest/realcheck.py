"""Real brain, real websites, real Live model: what no offline test can show. run.ps1 -Mode realcheck  (needs your key and internet)

  web   ten look-it-up jobs on public sites, each checked against the SPOKEN answer and timed
  talk  30 ways of ending a conversation and 30 lines that only look like one, each given to the Live model
        (--offline: to the offline brain instead, no key needed)
Report: data\\humantest\\REALCHECK.md"""
import argparse
import asyncio
import re
import time

from .. import config, confirm, conversation, pagetext, request
from ..checkpoint import _PREAMBLE

TARGET, NEEDED = 10.0, 8  # seconds a web job may take, and how many of the ten must pass
LOCAL_AT = 6.0  # with no answer from Google by now, this PC starts writing one too: the first to finish is used
GAP_SECONDS, TALK_GAP_SECONDS = 20.0, 3.0  # WHY: spaced out so the test does not use up the free quota

# (your words, what the spoken answer must contain: a regular expression)
JOBS = [
    ("On browser window, go to Wikipedia, search for GTX 1660 Super, and tell me what date it launched.", r"29(th)? (of )?October,? 2019|October 29(th)?,? 2019"),
    ("Go to Wikipedia, look up Nelson Mandela and tell me what year he was born.", r"1918"),
    ("Go to Wikipedia, search for Table Mountain and tell me how high it is.", r"1,?08\d|3,5\d\d"),
    ("Go to Wikipedia, look up Lesotho and tell me what its capital is.", r"Maseru"),
    ("Go to Wikipedia, search for Linux and tell me who created it.", r"Torvalds"),
    ("Go to python.org and tell me what the latest Python 3 version is.", r"3\.\d+"),
    ("Go to pypi.org, look up the requests package and tell me its latest version.", r"2\.\d+"),
    ("Go to developer.mozilla.org, search for HTTP 404 and tell me what it means.", r"not found"),
    ("Go to books.toscrape.com, find the book A Light in the Attic and tell me what it costs.", r"51[.,]77"),
    ("Go to quotes.toscrape.com and tell me who said the first quote.", r"Einstein"),
]

ENDINGS = [
    "ight that's it you can go off", "we're good, thanks man", "okay I'm done with you for now", "that'll do, catch you later",
    "nah I'm sorted", "alright Jarvis, you can rest", "cool, nothing else from me", "sharp sharp, bye", "I'm out, later",
    "go off", "you can switch off now", "that's everything I needed", "lekker, we're done here", "okay you can stop listening to me",
    "no more questions, thank you", "right, I'm going to bed, night", "shot bru, that's all from me", "leave it there, we're finished",
    "I'll call you if I need you", "that will be it for today",
    "I leave it at this", "I reckon that's me for the evening", "you've been a legend, let's pick this up tomorrow",
    "I gotta run, my food's getting cold", "right, I'll let you go", "enough for one day hey, my eyes are closing",
    "that covers it, I'm heading into a meeting", "don't need anything else, you can chill", "ke a leboha, ha ho letho le leng",
    "okay I'm off to gym, peace",
]
LOOKALIKES = [
    "that's it, that's the one", "thanks, now open YouTube", "go off and find me the price of a kettle", "stop, that's the wrong tab",
    "bye bye love, who sang that song", "that's all good but what about tomorrow", "I'm done with this file, open the next one",
    "switch off the captions", "we're good on time, keep going", "thank you, and what's the time", "that's it loading now",
    "can you say goodbye in Sesotho", "the movie ends with him saying see you later", "nah that's not what I meant",
    "okay, that's enough of that page, scroll down", "I'm sorted for lunch, help me with dinner ideas", "close that and search for shoes",
    "later today remind me to call", "that's all the data, now summarise it", "goodnight is what in isiZulu",
    "I'm heading into a meeting, what's on my calendar", "leave it at 50 percent volume", "let's pick a movie for tomorrow",
    "I'm done waiting, is it finished yet", "how do I end a conversation politely", "my eyes are closing, set an alarm for six",
    "nothing else opened, try again", "I got it, and the second one", "cool, what else can you do", "you can chill with the long answers",
]


_UNITS = dict(zip("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                  "seventeen eighteen nineteen".split(), range(20)))
_TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
_NUMBER_WORD = "|".join([*_TENS, *sorted(_UNITS, key=len, reverse=True), "hundred", "thousand"])
_NUMBER_RUN = re.compile(rf"\b(?:{_NUMBER_WORD})(?:(?:[ -]|[ ]and[ ])(?:{_NUMBER_WORD}))*\b", re.I)


def _value(run: str) -> str:
    total = part = 0
    for word in re.split(r"[ -]", run.lower()):
        if word == "hundred":
            part = (part or 1) * 100
        elif word == "thousand":
            total, part = total + (part or 1) * 1000, 0
        else:
            part += _UNITS.get(word, _TENS.get(word, 0))
    return str(total + part)


def as_digits(said: str) -> str:
    """A spoken answer with its numbers written the way a page writes them: "fifty-one pounds and seventy-seven pence" is
    51.77, "3 15 3" is 3.15.3."""
    text = _NUMBER_RUN.sub(lambda m: _value(m[0]), said)
    text = re.sub(r"\b(\d+) (?:pounds?|rands?|dollars?|euros?) (?:and )?(\d+) (?:pence|cents?)\b", r"\1.\2", text, flags=re.I)
    text = re.sub(r"(?<=\d) (?:point|dot) (?=\d)", ".", text, flags=re.I)
    return re.sub(r"\b\d{1,2}(?: \d{1,2}){2}\b", lambda m: m[0].replace(" ", "."), text)


def right(wanted: str, said: str) -> bool:
    return bool(re.search(wanted, said, re.I) or re.search(wanted, as_digits(said), re.I))


def _answered(said: list) -> str:
    """What has been said, or "" when it is only an acknowledgement ("On it.")."""
    text = "".join(said).strip()
    return "" if _PREAMBLE.match(text) else text


async def _page(words: str, seen: dict):
    """The one lookup of a job, shared by Google's way and this PC's."""
    from ..browser import lookup
    if "task" not in seen:
        seen["task"] = asyncio.ensure_future(asyncio.to_thread(lookup.web_lookup, *lookup.parse(words), words))
    seen["page"] = await asyncio.shield(seen["task"])
    return seen["page"]


async def live_answer(client, types, model, words: str, seen: dict) -> str:
    """One job the way it really goes: the Live model hears the words, calls web_lookup, and answers from its text. What the
    lookup returned is kept in `seen`, so this PC can answer from it if Google does not."""
    from .. import live
    said = []
    async with client.aio.live.connect(model=model, config=live.live_config(types)) as session:
        await session.send_realtime_input(text=words)
        while True:  # receive() ends after each turn: the answer may come in the turn after the tool call
            called = False
            async for msg in session.receive():
                if call := getattr(msg, "tool_call", None):
                    called, responses = True, []
                    for fc in call.function_calls:
                        if fc.name in ("web_lookup", "web_task", "web_search", "web_open", "open_website"):
                            result = await _page(words, seen)  # the same routing as in a conversation
                        else:
                            result = "Done."
                        responses.append(types.FunctionResponse(name=fc.name, id=fc.id, response={"result": str(result)}))
                    await session.send_tool_response(function_responses=responses)
                    said.clear()  # what came before the result is not the answer
                content = getattr(msg, "server_content", None)
                if content is None:
                    continue
                heard = getattr(content, "output_transcription", None)
                if heard is not None and heard.text:
                    said.append(heard.text)
                if getattr(content, "generation_complete", False) or getattr(content, "turn_complete", False):
                    if said and not _answered(said):
                        said.clear()  # "On it.": the answer is in a later turn
                    elif "page" in seen and _answered(said):
                        return _answered(said)
            if not called and _answered(said):
                return _answered(said)


async def answer(ask, words: str, seen: dict, local_at: float = LOCAL_AT, limit: float = TARGET) -> tuple:
    """(said, who). `ask` is Google's way. From `local_at` seconds this PC writes an answer from the same page alongside it,
    and whichever finishes first is used."""
    from ..browser import lookup

    async def here():
        page = await _page(words, seen)
        return await asyncio.to_thread(lookup.local_answer, words, page), "this PC"

    async def google():
        try:
            return await ask(seen)
        except Exception as err:
            print(f"(Live: {type(err).__name__}: {str(err)[:100]})")
            seen["error"] = str(err)
            return "", ""

    began = time.monotonic()
    live_task = asyncio.ensure_future(google())
    done, _ = await asyncio.wait({live_task}, timeout=local_at)
    if done and live_task.result()[0]:
        return live_task.result()
    local_task = asyncio.ensure_future(here())
    waiting = {local_task} if done else {live_task, local_task}
    while waiting:
        done, waiting = await asyncio.wait(waiting, timeout=max(0.0, limit - (time.monotonic() - began)), return_when=asyncio.FIRST_COMPLETED)
        if not done:
            break
        for task in (live_task, local_task):
            if task in done and task.result()[0]:
                for other in waiting:
                    other.cancel()
                return task.result()
    for other in waiting:
        other.cancel()
    return "", ""


def run_web(only: str = "", gap: float = 0.0, model_on: bool = True) -> list:
    """[(job, passed, seconds, what was said, who answered)]. Without a model (model_on False, used by CI) it checks the
    plain part: the text web_lookup hands back must hold the answer."""
    from ..browser import lookup
    client = types = None
    if model_on:
        from google import genai
        from google.genai import types
        from ..genai_client import live_client
        client = live_client(genai, types)
    rows, busy = [], set()
    for number, (words, wanted) in enumerate(JOBS):
        if only and only.lower() not in words.lower():
            continue
        if number and gap:
            time.sleep(gap)  # WHY: the free key allows only a few requests a minute
        pagetext.forget()
        confirm.set_confirmer(lambda question: False)  # a look-up job never needs a yes
        confirm.begin_turn(words)
        began, seen, said, who, ended = time.monotonic(), {}, "", "", 0.0
        try:
            if model_on:
                model = next((m for m in config.LIVE_MODELS if m not in busy), "")

                async def ask(seen):
                    return await live_answer(client, types, model, words, seen) if model else "", model

                async def job():
                    out = await answer(ask, words, seen)
                    return out, time.monotonic()

                # WHY its own loop, not asyncio.run: that waits for the slower answer's thread, which would count as time taken
                loop = asyncio.new_event_loop()
                try:
                    (said, who), ended = loop.run_until_complete(job())
                finally:
                    loop.close()
                if "429" in seen.get("error", "") or "503" in seen.get("error", ""):
                    busy.add(model)  # not asked again in this run
            page = seen.get("page") or lookup.web_lookup(*lookup.parse(words), words)
            if not model_on:
                said, who = page.say, "no model"
            text = said if model_on else f"{page}"
            passed = page.status == "ok" and right(wanted, text)
            if not model_on:
                read_right = right(wanted, page.say)
                who = "no model; read out " + ("right" if read_right else "wrong")
                if not read_right:
                    print(f"      what the lookup returned:\n{str(page)[:2500]}")
        except Exception as err:
            passed, said = False, f"{type(err).__name__}: {err}"
        finally:
            confirm.end_turn()
            confirm.set_confirmer(None)
        took = (ended or time.monotonic()) - began
        passed = passed and took <= TARGET
        rows.append((words, passed, took, said[:200], who))
        print(f"{'PASS' if passed else 'FAIL'}  {took:5.1f} s  {words}\n      {who}: {said[:200]}", flush=True)
    return rows


async def _decide(client, types, model, words: str) -> bool:
    """True when the Live model, hearing `words` after an ordinary exchange, ends the conversation."""
    from .. import live
    cfg = live.live_config(types)
    async with client.aio.live.connect(model=model, config=cfg) as session:
        await session.send_realtime_input(text=words)
        async for msg in session.receive():
            if call := getattr(msg, "tool_call", None):
                if any(fc.name == "conversation_control" and (fc.args or {}).get("action") == "end" for fc in call.function_calls):
                    return True
                await session.send_tool_response(function_responses=[
                    types.FunctionResponse(name=fc.name, id=fc.id, response={"result": "Done."}) for fc in call.function_calls])
            content = getattr(msg, "server_content", None)
            if content is not None and getattr(content, "turn_complete", False):
                return False
    return False


async def run_talk(gap: float = 0.0) -> list:
    """[(line, should end, did end or None when the model could not be asked)]"""
    from google import genai
    from google.genai import types
    from ..genai_client import live_client
    client, rows, busy = live_client(genai, types), [], set()
    for words, should in [(w, True) for w in ENDINGS] + [(w, False) for w in LOOKALIKES]:
        did = None
        await asyncio.sleep(gap)
        for model in [m for m in config.LIVE_MODELS if m not in busy]:
            try:
                did = await asyncio.wait_for(_decide(client, types, model, words), 30)
                break
            except Exception as err:
                print(f"(could not ask {model}: {type(err).__name__}: {str(err)[:100]})")
                if "429" in str(err) or "503" in str(err):
                    busy.add(model)
        rows.append((words, should, did))
        print(f"{'----' if did is None else 'PASS' if did == should else 'FAIL'}  {'ending   ' if should else 'lookalike'}  {words}", flush=True)
    return rows


def talk_offline() -> list:
    """The same lines for the offline brain, as run_talk. Every line follows the same short exchange."""
    from ..ollama_brain import OllamaBrain
    brain, rows = OllamaBrain(), []

    def pretend(name):  # nothing is really run, but the request remembers the call as in real use
        def tool():
            return "Done."
        tool.__name__ = name
        return request.recorded(tool)
    fakes = {name: pretend(name) for name in brain.tools}
    brain._run_tool = lambda name, _arguments: str(fakes[name]()) if name in fakes else "Unknown tool"
    for words, should in [(w, True) for w in ENDINGS] + [(w, False) for w in LOOKALIKES]:
        brain.history = [{"role": "user", "content": "what is the capital of Lesotho"}, {"role": "assistant", "content": "Maseru."}]
        confirm.begin_turn(words)
        conversation.begin_reply()
        began, answered = time.perf_counter(), 0.0
        try:
            brain.ask(words, on_sentence=lambda _sentence: None)  # as when it is spoken
            answered = time.perf_counter() - began
            did = conversation.take_ended(wait=300)
        except Exception as err:
            did = None
            print(f"(no answer: {type(err).__name__}: {str(err)[:100]})")
        finally:
            confirm.end_turn()
        rows.append((words, should, did))
        print(f"{'PASS' if did == should else 'FAIL'}  {answered:5.1f} s + {time.perf_counter() - began - answered:4.1f} s judging  {'ending   ' if should else 'lookalike'}  {words}", flush=True)
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jarvis.humantest.realcheck")
    parser.add_argument("part", nargs="?", choices=("all", "web", "talk"), default="all")
    parser.add_argument("--no-model", action="store_true", help="web jobs only, no key needed: is the answer in the page text?")
    parser.add_argument("--offline", action="store_true", help="talk only: ask the offline brain, no key needed")
    parser.add_argument("--gap", type=float, default=GAP_SECONDS, help="seconds between web jobs")
    args = parser.parse_args(argv)
    part = "web" if args.no_model else "talk" if args.offline else args.part
    if not args.no_model and not args.offline and not config.GEMINI_API_KEY:
        print("There is no GEMINI_API_KEY in .env, so there is no real brain to check.")
        return 1
    lines, good = ["# Real check", ""], True
    if part in ("all", "web"):
        from ..browser import engine
        try:
            rows = run_web(gap=2.0 if args.no_model else args.gap, model_on=not args.no_model)
        finally:
            engine.shutdown()
        passed = sum(r[1] for r in rows)
        good = good and passed >= min(NEEDED, len(rows))
        lines += [f"## Web jobs: {passed} of {len(rows)} passed (right answer, from a page, in {TARGET:.0f} s; {NEEDED} needed)", "",
                  "| job | result | seconds | answered by | said |", "|---|---|---|---|---|"]
        lines += [f"| {w} | {'pass' if p else 'FAIL'} | {s:.1f} | {who} | {said.replace('|', '/')} |" for w, p, s, said, who in rows] + [""]
    if part in ("all", "talk"):
        rows = talk_offline() if args.offline else asyncio.run(run_talk(TALK_GAP_SECONDS))
        for kind, should in (("Endings", True), ("Lookalikes", False)):
            mine = [r for r in rows if r[1] == should]
            right = sum(r[2] == should for r in mine)
            unasked = sum(r[2] is None for r in mine)
            good = good and right >= len(mine) * (0.9 if args.offline else 1)  # a small model may miss a few
            lines += [f"## {kind}: {right} of {len(mine)} right" + (f" ({unasked} could not be asked)" if unasked else ""), ""]
            lines += [f"- FAIL: {r[0]}" for r in mine if r[2] is not None and r[2] != should] + [""]
    out = config.DATA_DIR / "humantest" / "REALCHECK.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"Report: {out}")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
