"""PC-control benchmark: 20 real Windows tasks, several runs each, measured by things that are NOT the model's word.

    run.ps1 -Mode pcbench                  scripted brain (no key, no model): tests the real tool path on your PC
    run.ps1 -Mode pcbench -Brain real      Gemini (then Ollama) does the planning from a spoken-style request
    python -m jarvis.pcbench --list        show the 35 tasks

Parts: env.py (Windows windows/UIA/test page), tracker.py (counts wrong and unapproved actions), tasks.py (the 20 tasks),
run.py (runs them, report). Nothing here is invented: a number that was not measured is printed as "not measured"."""
