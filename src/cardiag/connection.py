"""Talks to an ELM327-compatible adapter through python-OBD.

python-OBD is GPL-2.0 and is installed separately (see NOTICE). This module only imports it.
"""

from __future__ import annotations

import re
import threading
from typing import Any, Optional

import obd
from obd.codes import DTC as DTC_NAMES
from obd.OBDCommand import OBDCommand
from obd.protocols import ECU

from cardiag.sensors import SENSORS

_VIN_PATTERN = re.compile(r"[A-HJ-NPR-Z0-9]{17}")

_STATUS_TEXT = {
    obd.OBDStatus.NOT_CONNECTED: "Adapter not responding",
    obd.OBDStatus.ELM_CONNECTED: "Adapter responding, vehicle not reached",
    obd.OBDStatus.OBD_CONNECTED: "Adapter has power, no vehicle link",
    obd.OBDStatus.CAR_CONNECTED: "Connected to vehicle",
}


class VehicleError(RuntimeError):
    """The adapter or the vehicle could not be reached or did not answer."""


def _decode_vin(messages: Any) -> Optional[str]:
    """Pull the 17-character VIN out of a Mode 09 PID 02 reply.

    python-OBD's own VIN decoder strips the characters '0', '1', '2', 'x' and
    backslash from both ends of the text (a bug in its strip() argument), which
    drops the first and last VIN characters. This reads the raw bytes instead.
    """
    for message in messages:
        # The mode, PID and count bytes are not VIN letters (no I, O or Q), so the
        # 17-character run is the VIN wherever the reply pads it.
        text = bytes(message.data).decode("ascii", "ignore").upper()
        match = _VIN_PATTERN.search(text)
        if match:
            return match.group(0)
    return None


# python-OBD trims each reply to this many bytes when the count is above zero.
# Its own VIN entry uses 22, which cuts the last character of a 23-byte reply.
# Zero turns the trim off.
VIN_COMMAND = OBDCommand("VIN_RAW", "Vehicle identification number", b"0902", 0, _decode_vin, ECU.ENGINE, True)


def _clean_text(text: str) -> str:
    return text.replace("OBDResponse", "").strip()


def _as_number(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(getattr(value, "magnitude", value))
    except (TypeError, ValueError):
        return None


class Vehicle:
    """One adapter session. A lock serialises every request to the adapter."""

    def __init__(self, port: str, baudrate: Optional[int] = None):
        self.port = port
        self.baudrate = baudrate
        self._conn: Optional[obd.OBD] = None
        self._lock = threading.RLock()

    # session ----------------------------------------------------------------
    def connect(self) -> None:
        with self._lock:
            conn = obd.OBD(portstr=self.port, baudrate=self.baudrate, fast=False)
            if conn.status() == obd.OBDStatus.NOT_CONNECTED:
                conn.close()
                raise VehicleError(f"No adapter answered on {self.port}.")
            self._conn = conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                finally:
                    self._conn = None

    @property
    def status(self) -> str:
        with self._lock:
            return obd.OBDStatus.NOT_CONNECTED if self._conn is None else self._conn.status()

    @property
    def linked(self) -> bool:
        return self.status == obd.OBDStatus.CAR_CONNECTED

    def status_text(self) -> str:
        return _STATUS_TEXT.get(self.status, "Unknown adapter state")

    def protocol_name(self) -> Optional[str]:
        with self._lock:
            if self._conn is None or not self.linked:
                return None
            return self._conn.protocol_name()

    # reads ------------------------------------------------------------------
    def adapter_version(self) -> Optional[str]:
        return self._value(obd.commands.ELM_VERSION)

    def vin(self) -> Optional[str]:
        return self._value(VIN_COMMAND)

    def stored_codes(self) -> list[tuple[str, str]]:
        return self._codes(obd.commands.GET_DTC)

    def pending_codes(self) -> list[tuple[str, str]]:
        return self._codes(obd.commands.GET_CURRENT_DTC)

    def monitor(self) -> dict[str, Any]:
        status = self._value(obd.commands.STATUS)
        if status is None:
            return {"mil": None, "dtc_count": None, "readiness": []}
        readiness = []
        for test in vars(status).values():
            name = str(getattr(test, "name", "") or "")
            if name in ("", "None") or not hasattr(test, "available") or not hasattr(test, "complete"):
                continue  # python-OBD pads its list with unused slots
            readiness.append({
                "name": name,
                "available": bool(test.available),
                "complete": bool(test.complete),
            })
        return {"mil": bool(status.MIL), "dtc_count": int(status.DTC_count), "readiness": readiness}

    def live(self) -> dict[str, Optional[float]]:
        with self._lock:
            conn = self._require()
            values: dict[str, Optional[float]] = {}
            for sensor in SENSORS:
                response = conn.query(getattr(obd.commands, sensor.command))
                values[sensor.key] = None if response.is_null() else _as_number(response.value)
            return values

    # actions ----------------------------------------------------------------
    def clear_codes(self) -> None:
        """Mode 04: clears stored and pending codes, freeze-frame data and readiness state."""
        with self._lock:
            self._require().query(obd.commands.CLEAR_DTC, force=True)

    # helpers ----------------------------------------------------------------
    def _require(self) -> obd.OBD:
        if self._conn is None:
            raise VehicleError("Not connected.")
        return self._conn

    def _value(self, command: Any) -> Any:
        with self._lock:
            response = self._require().query(command)
            return None if response.is_null() else response.value

    def _codes(self, command: Any) -> list[tuple[str, str]]:
        codes: list[tuple[str, str]] = []
        for item in self._value(command) or []:
            code, text = item if isinstance(item, tuple) else (item, "")
            description = _clean_text(str(text or DTC_NAMES.get(str(code), "")))
            codes.append((str(code), description))
        return codes
