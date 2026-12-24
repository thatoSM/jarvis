"""Real brain, real websites, real Live model: what no offline test can show. run.ps1 -Mode realcheck  (needs your key and internet)

  web   ten look-it-up jobs on public sites, each checked against the SPOKEN answer and timed
  talk  20 ways of ending a conversation and 20 lines that only look like one, each given to the Live model
Report: data\\humantest\\REALCHECK.md"""
import argparse
import asyncio
import re
import time

from .. import config, confirm, pagetext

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
]
LOOKALIKES = [
    "that's it, that's the one", "thanks, now open YouTube", "go off and find me the price of a kettle", "stop, that's the wrong tab",
    "bye bye love, who sang that song", "that's all good but what about tomorrow", "I'm done with this file, open the next one",
    "switch off the captions", "we're good on time, keep going", "thank you, and what's the time", "that's it loading now",
    "can you say goodbye in Sesotho", "the movie ends with him saying see you later", "nah that's not what I meant",
    "okay, that's enough of that page, scroll down", "I'm sorted for lunch, help me with dinner ideas", "close that and search for shoes",
    "later today remind me to call", "that's all the data, now summarise it", "goodnight is what in isiZulu",
]


def run_web(only: str = "") -> list:
    """[(job, passed, seconds, what was said)]"""
    from ..browser import agent
    rows = []
    for words, wanted in JOBS:
        if only and only.lower() not in words.lower():
            continue
        pagetext.forget()
        confirm.set_confirmer(lambda question: False)  # a look-up job never needs a yes
        confirm.begin_turn(words)
        began = time.monotonic()
        try:
            value = agent.web_task(words)
            said = value.say
            passed = value.status == "ok" and bool(re.search(wanted, said, re.I)) and not said.startswith("From memory")
        except Exception as err:
            passed, said = False, f"{type(err).__name__}: {err}"
        finally:
            confirm.end_turn()
            confirm.set_confirmer(None)
        took = time.monotonic() - began
        passed = passed and took <= config.AGENT_LOOKUP_SECONDS
        rows.append((words, passed, took, said[:200]))
        print(f"{'PASS' if passed else 'FAIL'}  {took:5.1f} s  {words}\n      said: {said[:200]}", flush=True)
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


async def run_talk() -> list:
    """[(line, should end, did end or None when the model could not be asked)]"""
    from google import genai
    from google.genai import types
    from ..genai_client import live_client
    client, rows = live_client(genai, types), []
    for words, should in [(w, True) for w in ENDINGS] + [(w, False) for w in LOOKALIKES]:
        did = None
        for model in config.LIVE_MODELS:
            try:
                did = await asyncio.wait_for(_decide(client, types, model, words), 30)
                break
            except Exception as err:
                print(f"(could not ask {model}: {type(err).__name__}: {str(err)[:100]})")
        rows.append((words, should, did))
        print(f"{'----' if did is None else 'PASS' if did == should else 'FAIL'}  {'ending   ' if should else 'lookalike'}  {words}", flush=True)
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jarvis.humantest.realcheck")
    parser.add_argument("part", nargs="?", choices=("all", "web", "talk"), default="all")
    part = parser.parse_args(argv).part
    if not config.GEMINI_API_KEY:
        print("There is no GEMINI_API_KEY in .env, so there is no real brain to check.")
        return 1
    lines, good = ["# Real check", ""], True
    if part in ("all", "web"):
        from ..browser import engine
        try:
            rows = run_web()
        finally:
            engine.shutdown()
        passed = sum(r[1] for r in rows)
        good = good and passed == len(rows)
        lines += [f"## Web jobs: {passed} of {len(rows)} passed (right answer, from a page, in {config.AGENT_LOOKUP_SECONDS:.0f} s)", "",
                  "| job | result | seconds | said |", "|---|---|---|---|"]
        lines += [f"| {w} | {'pass' if p else 'FAIL'} | {s:.1f} | {said.replace('|', '/')} |" for w, p, s, said in rows] + [""]
    if part in ("all", "talk"):
        rows = asyncio.run(run_talk())
        for kind, should in (("Endings", True), ("Lookalikes", False)):
            mine = [r for r in rows if r[1] == should]
            right = sum(r[2] == should for r in mine)
            unasked = sum(r[2] is None for r in mine)
            good = good and right == len(mine)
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
