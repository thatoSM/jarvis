"""GPU temperature and VRAM through nvidia-smi (installed with the NVIDIA driver, nothing to pip install)."""
import shutil
import subprocess
from collections import namedtuple
from .winproc import NO_WINDOW

GpuInfo = namedtuple("GpuInfo", "name temp_c used_mb total_mb")


def parse(text: str):
    """One CSV line from nvidia-smi: 'NVIDIA GeForce GTX 1660 SUPER, 61, 1203, 6144'. None if it does not parse."""
    try:
        name, temp, used, total = [p.strip() for p in text.strip().splitlines()[0].split(",")]
        return GpuInfo(name, int(temp), int(used), int(total))
    except (ValueError, IndexError):
        return None


def read():
    """Current GPU info, or None when there is no NVIDIA GPU / driver."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,temperature.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse(out.stdout) if out.returncode == 0 else None
