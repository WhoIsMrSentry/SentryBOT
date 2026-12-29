"""The operating system's own Python. On a Pi the camera packages come from apt and exist only there."""
from __future__ import annotations

from functools import lru_cache
import os
import subprocess
import sys
from typing import Optional

SYSTEM_PYTHONS = ("/usr/bin/python3", "/usr/bin/python3.13", "/usr/bin/python3.12", "/usr/bin/python3.11")
_HAS = "import sys, importlib.util as u; sys.exit(not all(u.find_spec(n) for n in sys.argv[1:]))"


@lru_cache(maxsize=None)
def system_python_with(*modules: str) -> Optional[str]:
    """Path of a system Python in which all of `modules` are installed. Remembered until the robot restarts."""
    for path in SYSTEM_PYTHONS:
        if not os.path.isfile(path) or path == sys.executable:
            continue
        try:
            if subprocess.run([path, "-c", _HAS, *modules], capture_output=True, timeout=10).returncode == 0:
                return path
        except (OSError, subprocess.SubprocessError):
            continue
    return None
