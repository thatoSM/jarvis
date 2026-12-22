"""A window with known text, so the daily 30 can check that Jarvis really read the screen.
python -m jarvis.practicewindow "the text to show" """
import sys

TITLE = "Daily30 practice page"  # must not start with "Jarvis": the screen reader skips Jarvis's own windows


def main(text):
    import tkinter  # here: daily30 only needs TITLE, and CI's Linux has no tkinter
    root = tkinter.Tk()
    root.title(TITLE)
    root.geometry("1000x500+80+80")
    root.configure(bg="white")
    tkinter.Label(root, text=text, font=("Arial", 24), bg="white", fg="black", justify="left", wraplength=940).pack(padx=30, pady=30, anchor="w")
    root.attributes("-topmost", True)
    root.after(200, root.focus_force)
    root.after(120_000, root.destroy)  # never left behind if daily30 is stopped half-way
    root.mainloop()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "Practice page")
