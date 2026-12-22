from datetime import datetime

from .. import result as res


def get_time() -> str:
    """Get the current local date and time."""
    now = datetime.now()
    return res.ok(now.strftime("%A %d %B %Y, %H:%M"), "the PC clock", say=f"The time is {now:%H:%M}.")
