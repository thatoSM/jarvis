"""Example plugin with no permissions. "Turn on the dice plugin", then "roll two dice with the dice plugin"."""
import random
import re

PLUGIN = {"name": "dice", "what": "Rolls dice.", "permissions": []}


def run(text: str) -> str:
    words = {"two": 2, "three": 3, "four": 4, "five": 5}
    number = re.search(r"\d+|two|three|four|five", text.lower())
    count = min(int(words.get(number[0], number[0])), 10) if number else 1
    rolls = [random.randint(1, 6) for _ in range(max(count, 1))]
    return f"You rolled {', '.join(map(str, rolls))}."
