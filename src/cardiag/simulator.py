"""ELM327 v1.5 emulator on a pseudo-terminal.

The app and its tests talk to this fake adapter through a real serial device
path, so python-OBD runs its normal initialisation and query code. Vehicle
values are synthetic. The VIN is the public example from the VIN standard.
"""

from __future__ import annotations

import os
import random
import select
import struct
import threading
from dataclasses import dataclass, field

SIM_VIN = "1M8GDM9AXKP042788"
ELM_VERSION = "ELM327 v1.5"
SIM_PROTOCOL = "A6"  # ISO 15765-4, CAN 11-bit / 500 kbaud
ECU_TX = "7E8"


@dataclass
class SimVehicle:
    vin: str = SIM_VIN
    rpm: float = 780.0
    speed_kmh: float = 0.0
    coolant_c: float = 88.0
    intake_c: float = 31.0
    engine_load: float = 27.0
    throttle: float = 14.0
    maf_gps: float = 3.6
    stft1: float = 2.3
    ltft1: float = 11.0
    stft2: float = 0.0
    ltft2: float = 0.0
    battery_v: float = 14.1
    fuel_pct: float = 62.0
    runtime_s: int = 600
    mil: bool = True
    stored: list[str] = field(default_factory=lambda: ["P0171", "P0133"])
    pending: list[str] = field(default_factory=list)
    jitter: bool = False  # demo mode: values drift and the engine warms up

    def tick(self) -> None:
        if self.jitter:
            self.rpm = min(900.0, max(650.0, self.rpm + random.uniform(-15, 15)))
            self.coolant_c = min(92.0, self.coolant_c + 0.05)
            self.runtime_s += 1


def _hex(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


def _clamp(value: float, low: int = 0, high: int = 255) -> int:
    return max(low, min(high, int(round(value))))


def _pair(raw: float) -> bytes:
    raw = _clamp(raw, 0, 0xFFFF)
    return bytes([raw >> 8, raw & 0xFF])


def _trim(percent: float) -> int:
    return _clamp(128 + percent * 128 / 100)


def _values(v: SimVehicle) -> dict[int, bytes]:
    """Data bytes (after the 0x41 reply byte and the PID) for each simulated PID."""
    return {
        0x01: bytes([(0x80 if v.mil else 0) | min(len(v.stored), 0x7F), 0x07, 0x00, 0x00]),
        0x03: bytes([0x02, 0x00]),
        0x04: bytes([_clamp(v.engine_load * 255 / 100)]),
        0x05: bytes([_clamp(v.coolant_c + 40)]),
        0x06: bytes([_trim(v.stft1)]),
        0x07: bytes([_trim(v.ltft1)]),
        0x08: bytes([_trim(v.stft2)]),
        0x09: bytes([_trim(v.ltft2)]),
        0x0C: _pair(v.rpm * 4),
        0x0D: bytes([_clamp(v.speed_kmh)]),
        0x0F: bytes([_clamp(v.intake_c + 40)]),
        0x10: _pair(v.maf_gps * 100),
        0x11: bytes([_clamp(v.throttle * 255 / 100)]),
        0x1F: _pair(v.runtime_s),
        0x21: _pair(0),
        0x2F: bytes([_clamp(v.fuel_pct * 255 / 100)]),
        0x42: _pair(v.battery_v * 1000),
    }


_SUPPORTED = set(_values(SimVehicle())) | {0x20, 0x40}  # 0x20 and 0x40 announce the next PID ranges


def _mask(base: int) -> bytes:
    """Supported-PID bitmap for the range base+1 .. base+0x20 (ISO 15031-5)."""
    bits = 0
    for pid in range(base + 1, base + 0x21):
        if pid in _SUPPORTED:
            bits |= 1 << (base + 0x20 - pid)
    return struct.pack(">I", bits)


def _frame(payload: bytes) -> str:
    if len(payload) > 7:
        raise ValueError("a single CAN frame carries at most 7 data bytes")
    return f"{ECU_TX} {len(payload):02X} {_hex(payload)}"


def _vin_frames(vin: str) -> list[str]:
    """ISO 15765-2 multi-frame reply to Mode 09 PID 02 (a 17-character VIN)."""
    data = bytes([0x49, 0x02, 0x01, 0x00, 0x00, 0x00]) + vin.encode("ascii")  # 23 bytes: header, 3 pad bytes, VIN
    lines = [f"{ECU_TX} 10 {len(data):02X} {_hex(data[:6])}"]
    for seq, start in enumerate(range(6, len(data), 7), start=1):
        chunk = data[start:start + 7].ljust(7, b"\x00")
        lines.append(f"{ECU_TX} {0x20 | (seq & 0x0F):02X} {_hex(chunk)}")
    return lines


def _dtc_bytes(code: str) -> bytes:
    letter = {"P": 0, "C": 1, "B": 2, "U": 3}[code[0]]
    value = (letter << 14) | (int(code[1], 16) << 12) | int(code[2:], 16)
    return bytes([value >> 8, value & 0xFF])


def _dtc_frames(reply_mode: int, codes: list[str]) -> list[str]:
    if len(codes) > 2:
        raise ValueError("the simulator sends at most two trouble codes")
    payload = bytes([reply_mode, len(codes)]) + b"".join(_dtc_bytes(c) for c in codes)
    return [_frame(payload)]


class ELM327Simulator:
    """Serves ELM327 responses on the slave end of a pty. The path is in `.path`."""

    def __init__(self, vehicle: SimVehicle | None = None):
        self.vehicle = vehicle or SimVehicle()
        self.master, self.slave = os.openpty()
        self.path = os.ttyname(self.slave)
        self.echo = True
        self._buffer = b""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="elm327-sim", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        for fd in (self.master, self.slave):
            try:
                os.close(fd)
            except OSError:
                pass

    def respond(self, line: str) -> str:
        """Full ELM327 output for one command: optional echo, reply lines, then the prompt."""
        command = line.replace(" ", "").upper()
        text = command + "\r" if self.echo else ""
        lines = self._execute(command)
        if lines:
            text += "\r".join(lines) + "\r"
        return text + "\r>"

    def _execute(self, command: str) -> list[str]:
        v = self.vehicle
        if command.startswith("AT"):
            if command == "ATE0":
                self.echo = False
            elif command == "ATE1":
                self.echo = True
            elif command in ("ATZ", "ATI"):
                return [ELM_VERSION]
            elif command == "ATRV":
                return [f"{v.battery_v:.1f}V"]
            elif command == "ATDPN":
                return [SIM_PROTOCOL]
            return ["OK"]
        if len(command) == 4 and command.startswith("01"):
            v.tick()
            pid = int(command[2:], 16)
            if pid in (0x00, 0x20, 0x40, 0x60):
                return [_frame(bytes([0x41, pid]) + _mask(pid))]
            data = _values(v).get(pid)
            return [_frame(bytes([0x41, pid]) + data)] if data is not None else ["NO DATA"]
        if command == "0900":  # Mode 09 support bitmap: advertise PID 02 (VIN)
            return [_frame(bytes([0x49, 0x00]) + struct.pack(">I", 1 << 30))]
        if command == "0902":
            return _vin_frames(v.vin)
        if command == "03":
            return _dtc_frames(0x43, v.stored)
        if command == "07":
            return _dtc_frames(0x47, v.pending)
        if command == "04":
            v.stored, v.pending, v.mil = [], [], False
            return [_frame(b"\x44")]
        return ["NO DATA"]

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                ready, _, _ = select.select([self.master], [], [], 0.05)
                if not ready:
                    continue
                data = os.read(self.master, 1024)
            except OSError:
                break
            if not data:
                continue
            self._buffer += data
            while True:
                cuts = [i for i in (self._buffer.find(b"\r"), self._buffer.find(b"\n")) if i >= 0]
                if not cuts:
                    break
                cut = min(cuts)
                line = self._buffer[:cut].decode("ascii", "replace")
                self._buffer = self._buffer[cut + 1:]
                if line.strip():
                    try:
                        os.write(self.master, self.respond(line).encode("ascii"))
                    except OSError:
                        return
