from .brain import Brain


def main():
    brain = Brain()
    print("Jarvis online. Type 'quit' to exit.")
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text.lower() in {"quit", "exit"}:
            break
        try:
            print(f"Jarvis: {brain.ask(text)}")
        except Exception as err:  # e.g. quota or network; keep the loop alive
            print(f"Jarvis: Sorry, something went wrong ({err})")
    print("Goodbye.")


if __name__ == "__main__":
    main()
