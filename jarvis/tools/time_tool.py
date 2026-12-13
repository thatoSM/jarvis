from datetime import datetime


def get_time() -> str:
    """Get the current local date and time."""
    return datetime.now().strftime("%A %d %B %Y, %H:%M")
