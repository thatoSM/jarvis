"""Temporary: which way of asking lets the small model tell a goodbye? Prints the raw answers. Removed before the merge."""
import json, sys, time, urllib.request
sys.path.insert(0, ".")
from jarvis import config
from jarvis.humantest.realcheck import ENDINGS, LOOKALIKES
from jarvis.ollama_brain import OllamaBrain

brain = OllamaBrain()
CHAT = [{"role": "system", "content": config.system_prompt(local=True)}, {"role": "user", "content": "what is the capital of Lesotho"},
        {"role": "assistant", "content": "Maseru."}]
SHOTS = '"bye" = done. "thanks, I have what I came for" = done. "time for me to sleep" = done. "what is sleep" = more. "thanks, next question" = more. "stop the music" = more.'
A = 'My last message was: "{}". Was I signing off there: saying goodbye, going away, telling you that I need nothing more, or letting you rest? Answer with one word, yes or no.'
B = 'Do not answer this message, only label it: "{}". Label it done if the speaker is leaving or needs nothing more from you. Label it more if they want something or keep talking. Reply with the label only.'
SYS = "You label the last thing a person said to a voice assistant. done = they are leaving, saying goodbye, or need nothing more. more = they ask, tell or correct something, or keep talking. Reply with one word: done or more."
ENUM = {"type": "object", "properties": {"label": {"type": "string", "enum": ["done", "more"]}}, "required": ["label"]}
def full(q, fmt=None): return lambda w: (CHAT + [{"role": "user", "content": q.format(w)}], brain.schemas, fmt)
VARIANTS = {
    "yesno": full(A), "label": full(B), "label+shots": full(B + " Examples: " + SHOTS), "label+shots+format": full(B + " Examples: " + SHOTS, ENUM),
    "short": lambda w: ([{"role": "system", "content": SYS}, {"role": "user", "content": w}], None, None),
    "short+shots": lambda w: ([{"role": "system", "content": SYS + " Examples: " + SHOTS}, {"role": "user", "content": f'"{w}"'}], None, None),
}
def ask(messages, tools, fmt):
    body = {"model": brain.model, "messages": messages, "stream": False, "think": False, "keep_alive": "30m",
            "options": {"num_ctx": config.OLLAMA_NUM_CTX, "temperature": 0, "num_predict": 12}}
    if tools: body["tools"] = tools
    if fmt: body["format"] = fmt
    req = urllib.request.Request(brain.host + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    m = json.load(urllib.request.urlopen(req, timeout=900))["message"]
    return (m.get("content") or "") + ("" if not m.get("tool_calls") else " TOOL " + m["tool_calls"][0]["function"]["name"])
for name in sys.argv[1].split(","):
    good, t = [0, 0], time.time()
    for should, lines in ((1, ENDINGS), (0, LOOKALIKES)):
        for w in lines:
            raw = ask(*VARIANTS[name](w))
            said = any(x in raw.lower() for x in ("yes", "done"))
            good[not should] += said == bool(should)
            print(f"{name} | {'ok ' if said == bool(should) else 'BAD'} | {w} | {raw!r}", flush=True)
    print(f"RESULT {name}: endings {good[0]}/{len(ENDINGS)}, lookalikes {good[1]}/{len(LOOKALIKES)}, {(time.time() - t) / 60:.1f} min", flush=True)
