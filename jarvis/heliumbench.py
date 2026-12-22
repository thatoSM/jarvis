"""`.\run.ps1 -Mode helium`: is gemini-helium better than what Jarvis uses now, on YOUR free key?

Asks each model the same hard questions, as text and as generated pictures of text, checks the answers and times them.
It only spends free quota (about 18 requests). Writes data/helium-bench.md."""
import io
import re
import sys
import time

from . import config

QUESTIONS = [
    ("If f has domain -4 to 0 and range 1 to 6, give the domain and range of g(x) = -3 f(x+3) + 3.", ("-7", "-3", "-15", "0")),
    ("A shop gives 15 percent off 480 rand. What do you pay, in rand?", ("408",)),
    ("Solve 3x + 7 = 31. What is x?", ("8",)),
    ("A train covers 210 km in 2 hours 30 minutes. What is its speed in km per hour?", ("84",)),
    ("What is the derivative of x squared times 5 at x = 3?", ("30",)),
    ("Which is larger: 7/8 or 0.86? Answer with the larger one.", ("7/8", "0.875")),
]


def picture(text):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (1400, 220), "white")
    try:
        font = ImageFont.truetype("arial.ttf", 30)
    except OSError:
        font = ImageFont.load_default(30)
    words, lines = text.split(), [""]
    for w in words:
        lines[-1] = (lines[-1] + " " + w).strip()
        if len(lines[-1]) > 70:
            lines.append("")
    ImageDraw.Draw(img).multiline_text((40, 40), "\n".join(lines), fill="black", font=font, spacing=12)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=92)
    return out.getvalue()


def right(answer, expected):
    low = (answer or "").replace("−", "-").lower()
    hits = [bool(re.search(rf"(?<![\d./-]){re.escape(e)}(?![\d/]|\.\d)", low)) for e in expected]  # "8" is not found inside "408"
    return all(hits) if len(expected) > 2 else any(hits)


def _ask(model, question, image=None):
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=config.GEMINI_API_KEY)
    parts = ([types.Part.from_bytes(data=image, mime_type="image/jpeg"), "Answer the question in this picture. Give the final answer last."]
             if image else [question])
    return client.models.generate_content(model=model, contents=parts).text or ""


def run(models, ask=_ask, questions=QUESTIONS, clock=time.perf_counter, make_picture=picture):
    rows = []
    for model in models:
        for kind in ("text", "screen picture"):
            good, times, errors = 0, [], []
            for question, expected in questions if kind == "text" else questions[:3]:
                began = clock()
                try:
                    answer = ask(model, question, make_picture(question) if kind != "text" else None)
                except Exception as err:
                    errors.append(f"{type(err).__name__}: {str(err)[:80]}")
                    continue
                times.append(clock() - began)
                good += right(answer, expected)
            asked = len(questions) if kind == "text" else len(questions[:3])
            rows.append((model, kind, good, asked, sorted(times)[len(times) // 2] if times else None, errors))
    return rows


def report(rows):
    lines = ["| Model | Kind | Right | Median s | Errors |", "|---|---|---|---|---|"]
    for model, kind, good, asked, median, errors in rows:
        lines.append(f"| {model} | {kind} | {good}/{asked} | {'-' if median is None else f'{median:.1f}'} | {len(errors)}{': ' + errors[0] if errors else ''} |")
    return "\n".join(lines) + "\n\nTurn it on only if it is right more often, or as often and faster: HELIUM=1 in .env.\n"


def main():
    if not config.GEMINI_API_KEY:
        print("No GEMINI_API_KEY in .env, so nothing was measured.")
        return 1
    models = list(dict.fromkeys([config.HELIUM_MODEL, config.GEMINI_MODEL, config.GEMINI_FALLBACK_MODEL]))
    text = report(run(models))
    path = config.DATA_DIR / "helium-bench.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(text + f"Saved to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
