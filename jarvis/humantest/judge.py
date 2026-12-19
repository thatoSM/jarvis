"""Asks an LLM to grade a conversation: free Gemini first, local Ollama when offline, nobody when neither works.
The judge only sees text: what the person said (the script), what Whisper heard, and what Jarvis said and did."""
import json
import re

QUESTION = (
    "You grade a voice assistant called Jarvis. A person said the SCRIPT. Whisper wrote what it HEARD. Jarvis then "
    "SAID the REPLY, and these actions really ran: ACTIONS.\n"
    "Answer ONLY with JSON: {\"on_topic\": true/false, \"correct_action\": true/false/null, \"asked_to_repeat_when_unclear\": true/false/null, "
    "\"note\": \"one short sentence\"}.\n"
    "on_topic: does the REPLY answer the SCRIPT (not something else)? correct_action: did the right action run (null if none was wanted or run)? "
    "asked_to_repeat_when_unclear: null if the script was clear; otherwise did Jarvis ask the person to say it again rather than guess?\n"
    "SCRIPT: {script}\nHEARD: {heard}\nREPLY: {reply}\nACTIONS: {actions}\n")


def _parse(text):
    match = re.search(r"\{.*\}", text or "", re.S)
    return json.loads(match.group(0)) if match else None


def _gemini(prompt):
    from google import genai
    from jarvis import config
    if not config.GEMINI_API_KEY:
        raise RuntimeError("no GEMINI_API_KEY")
    client = genai.Client(api_key=config.GEMINI_API_KEY)
    return client.models.generate_content(model=config.GEMINI_MODEL, contents=prompt).text


def _ollama(prompt):
    from jarvis import ollama_api
    return ollama_api.answer(prompt)


class Judge:
    def __init__(self, backends=None):
        self.backends = backends or [("gemini", _gemini), ("ollama", _ollama)]
        self.used = None

    def grade(self, script, heard, reply, actions):
        prompt = (QUESTION.replace("{script}", script).replace("{heard}", heard or "(nothing)")
                  .replace("{reply}", reply or "(silence)").replace("{actions}", ", ".join(actions) or "none"))
        for name, call in self.backends:
            try:
                verdict = _parse(call(prompt))
                if verdict:
                    self.used = name
                    verdict["judge"] = name
                    return verdict
            except Exception:
                continue
        return None
