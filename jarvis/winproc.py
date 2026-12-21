"""One constant for every child process Jarvis starts.

WHY: Jarvis runs under pythonw (no console of its own), so Windows opens a NEW black console window for each child program
(nvidia-smi, git, cmd ...) unless we ask for none. tests/test_no_console_flash.py fails if any call forgets this."""
import os

# 0x08000000 = CREATE_NO_WINDOW. Other systems do not have the flag, so there it is 0 (no effect).
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
