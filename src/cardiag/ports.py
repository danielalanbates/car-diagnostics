"""Serial devices that could be an OBD-II adapter."""

from __future__ import annotations

import glob
import os

_SKIP_TOKENS = ("Bluetooth-Incoming-Port", "debug-console", "wlan-debug")
_PATTERNS = ("/dev/cu.*", "/dev/ttyUSB*", "/dev/ttyACM*", "/dev/rfcomm*")


def _label(name: str) -> str:
    if "usbserial" in name or "usbmodem" in name or name.startswith(("ttyUSB", "ttyACM")):
        return f"USB serial device ({name})"
    return f"Serial device ({name})"


def list_ports() -> list[dict[str, str]]:
    """Candidate serial devices, as {'path', 'label'} dicts. Empty when none are attached."""
    found: list[dict[str, str]] = []
    for pattern in _PATTERNS:
        for path in sorted(glob.glob(pattern)):
            name = os.path.basename(path)
            if any(token in name for token in _SKIP_TOKENS):
                continue
            found.append({"path": path, "label": _label(name)})
    return found
