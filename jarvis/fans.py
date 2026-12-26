"""Fans, through the free FanControl program (getfancontrol.com): switch between the configurations you saved there, by name.

Jarvis never writes a fan curve or a speed: a wrong one can overheat the PC. FanControl does not tell other programs which
configuration it is using while it runs, so a switch is never reported as done, only as asked for."""
import os
import sys
from pathlib import Path

from . import result as res

PROGRAM = "FanControl.exe"


def find_program():
    """The FanControl that is running, else the one in a usual place (or FANCONTROL_PATH in .env). None when there is none."""
    if sys.platform != "win32":
        return None
    import psutil
    for process in psutil.process_iter(["name", "exe"]):
        if (process.info["name"] or "").lower() == PROGRAM.lower() and process.info["exe"]:
            return Path(process.info["exe"])
    folders = [os.getenv("FANCONTROL_PATH"), *(os.path.join(root, "FanControl") for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
                                               if (root := os.getenv(name)))]
    return next((found for folder in folders if folder and (found := Path(folder) / PROGRAM).is_file()), None)


def saved(program) -> dict:
    """{name: file} of the configurations you saved in FanControl."""
    return {f.stem: f for f in sorted((program.parent / "Configurations").glob("*.json"))}


def _start(program, arguments) -> bool:
    import ctypes
    # WHY not subprocess: FanControl runs as administrator, and only this call lets Windows ask you for that
    return ctypes.windll.shell32.ShellExecuteW(None, "open", str(program), arguments, str(program.parent), 7) > 32


def use(name: str, program=None, start=_start):
    program = program or find_program()
    if program is None:
        text = "I did not find FanControl on this PC. It is free, from getfancontrol.com."
        return res.failed(text, "not_installed", say=text)
    plans = saved(program)
    want = name.strip().lower()
    fits = [n for n in plans if n.lower() == want] or [n for n in plans if want and want in n.lower()]
    if len(fits) != 1:
        text = "Your saved fan configurations are: " + ", ".join(plans) + "." if plans else "FanControl has no saved configurations yet."
        return res.asked(text + " Nothing was changed. If one of them clearly is what the user means, call this again with its exact name; else ask them which.", say=text)
    if not start(program, f'-m -c "{plans[fits[0]].name}"'):
        return res.failed("Windows did not let FanControl switch, so the fans are as they were.", "not_allowed", say="Windows did not let FanControl switch, so the fans are as they were.")
    text = f"I told FanControl to use {fits[0]}. It can't tell me whether it did, so listen to the fans."
    return res.unconfirmed(text, "cannot_be_read", say=text)
