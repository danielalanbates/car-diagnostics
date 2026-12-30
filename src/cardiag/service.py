"""One shared session for the GUI and the CLI: a connected vehicle, a poller and a session log."""

from __future__ import annotations

import copy
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from cardiag.analysis import Finding, assess, code_severity, health, warmup_findings
from cardiag.connection import Vehicle, VehicleError
from cardiag.logbook import SessionLog
from cardiag.ports import list_ports
from cardiag.sensors import SENSORS
from cardiag.simulator import ELM327Simulator, SimVehicle
from cardiag.vin import decode_vin

DEMO_PORT = "simulator"
DEMO_LABEL = "Simulated adapter (demo data, no car needed)"
SIM_BAUD = 38400
IDENTITY_EVERY = 10  # polls between refreshes of codes and readiness
HISTORY_LENGTH = 300  # samples kept for the trend chart
MAX_WARMUP_SAMPLES = 7200  # two hours at one reading a second


def _empty_state() -> dict[str, Any]:
    return {
        "connected": False,
        "connecting": False,
        "simulated": False,
        "port": None,
        "link": "Not connected",
        "adapter": None,
        "protocol": None,
        "vin": None,
        "mil": None,
        "dtc_count": None,
        "stored": [],
        "pending": [],
        "readiness": [],
        "live": {},
        "findings": [],
        "health": "idle",
        "elapsed_s": None,
        "updated": None,
        "error": None,
        "message": None,
        "history": [],
    }


def _live_block(values: dict[str, Optional[float]]) -> dict[str, dict[str, Any]]:
    return {
        sensor.key: {
            "label": sensor.label,
            "unit": sensor.unit,
            "decimals": sensor.decimals,
            "value": values.get(sensor.key),
        }
        for sensor in SENSORS
    }


def _code_rows(codes: list[tuple[str, str]], severity_of) -> list[dict[str, str]]:
    return [{"code": code, "text": text, "severity": severity_of(code)} for code, text in codes]


class Service:
    """Owns at most one vehicle session. Public methods are safe to call from any thread."""

    def __init__(self, data_dir: Path, poll_seconds: float = 1.0):
        self.data_dir = Path(data_dir)
        self.poll_seconds = poll_seconds
        self._lock = threading.RLock()
        self._state = _empty_state()
        self._vehicle: Optional[Vehicle] = None
        self._sim: Optional[ELM327Simulator] = None
        self._log: Optional[SessionLog] = None
        self._history: deque[dict[str, Any]] = deque(maxlen=HISTORY_LENGTH)
        self._samples: list[dict[str, Any]] = []
        self._codes: dict[str, Any] = {"stored": [], "pending": [], "monitor": {}}
        self._polls = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._poll_loop, name="cardiag-poller", daemon=True)

    # lifecycle ----------------------------------------------------------------
    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=5)
        self.disconnect()

    # public API ---------------------------------------------------------------
    def ports(self) -> list[dict[str, str]]:
        return [{"path": DEMO_PORT, "label": DEMO_LABEL}, *list_ports()]

    def state(self) -> dict[str, Any]:
        with self._lock:
            snapshot = copy.deepcopy(self._state)
            snapshot["history"] = list(self._history)
            return snapshot

    def connect(self, port: str) -> dict[str, Any]:
        with self._lock:
            if self._state["connecting"]:
                return self.state()
            self._disconnect_locked()
            self._state["connecting"] = True
        sim: Optional[ELM327Simulator] = None
        vehicle: Optional[Vehicle] = None
        try:
            if port == DEMO_PORT:
                sim = ELM327Simulator(SimVehicle(jitter=True, coolant_c=35.0))
                sim.start()
                path, baud, simulated = sim.path, SIM_BAUD, True
            elif port in {p["path"] for p in list_ports()}:
                path, baud, simulated = port, None, False
            else:
                raise VehicleError("That device is not in the list of serial ports.")
            vehicle = Vehicle(path, baud)
            vehicle.connect()
            raw_vin = vehicle.vin()
            vin = decode_vin(raw_vin).to_dict() if raw_vin else None
            log = SessionLog(self.data_dir / "sessions")
            codes = self._read_codes(vehicle)
            with self._lock:
                self._vehicle, self._sim, self._log = vehicle, sim, log
                self._codes = codes
                self._polls = 0
                self._state.update(
                    connected=True,
                    connecting=False,
                    simulated=simulated,
                    port=port,
                    link=vehicle.status_text(),
                    adapter=vehicle.adapter_version(),
                    protocol=vehicle.protocol_name(),
                    vin=vin,
                    health="waiting",
                    error=None,
                )
        except Exception as exc:  # every failure goes to the interface, never to a crash
            if vehicle is not None:
                vehicle.close()
            if sim is not None:
                sim.stop()
            with self._lock:
                self._state.update(connecting=False, error=str(exc) or exc.__class__.__name__)
        return self.state()

    def disconnect(self) -> dict[str, Any]:
        with self._lock:
            self._disconnect_locked()
        return self.state()

    def clear_codes(self) -> dict[str, Any]:
        with self._lock:
            vehicle = self._vehicle
        if vehicle is None:
            raise VehicleError("Not connected.")
        vehicle.clear_codes()
        codes = self._read_codes(vehicle)
        with self._lock:
            if self._vehicle is vehicle:
                self._codes = codes
                self._apply_codes_locked()
                self._state["message"] = (
                    "Codes cleared." if not codes["stored"]
                    else "Codes are still stored. Read again after the engine has run."
                )
        return self.state()

    # internals ----------------------------------------------------------------
    def _disconnect_locked(self) -> None:
        if self._vehicle is not None:
            self._vehicle.close()
        if self._log is not None:
            self._log.close()
        if self._sim is not None:
            self._sim.stop()
        self._vehicle = self._log = self._sim = None
        self._history.clear()
        self._samples.clear()
        self._codes = {"stored": [], "pending": [], "monitor": {}}
        self._polls = 0
        self._state = _empty_state()

    def _read_codes(self, vehicle: Vehicle) -> dict[str, Any]:
        return {
            "stored": vehicle.stored_codes(),
            "pending": vehicle.pending_codes(),
            "monitor": vehicle.monitor(),
        }

    def _apply_codes_locked(self) -> None:
        """Copy the latest code and readiness read into the published state. Caller holds the lock."""
        monitor = self._codes["monitor"] or {}
        mil = monitor.get("mil")
        self._state.update(
            mil=mil,
            dtc_count=monitor.get("dtc_count"),
            stored=_code_rows(self._codes["stored"], lambda code: code_severity(code, bool(mil))),
            pending=_code_rows(self._codes["pending"], lambda code: "info"),
            readiness=monitor.get("readiness", []),
        )

    def _poll_loop(self) -> None:
        while not self._stop.wait(self.poll_seconds):
            try:
                self._poll_once()
            except Exception as exc:  # an adapter fault must not stop the server
                with self._lock:
                    self._state["error"] = f"Read failed: {exc}"

    def _poll_once(self) -> None:
        with self._lock:
            vehicle, log = self._vehicle, self._log
            refresh_codes = self._polls % IDENTITY_EVERY == 0
            self._polls += 1
        if vehicle is None or log is None:
            return
        try:
            codes = self._read_codes(vehicle) if refresh_codes else None
            linked = vehicle.linked
            link = vehicle.status_text()
            values = vehicle.live() if linked else {}
        except VehicleError as exc:
            with self._lock:
                if self._vehicle is vehicle:
                    self._state["error"] = str(exc)
            return
        with self._lock:
            if self._vehicle is not vehicle:
                return  # disconnected while the read was running
            if codes is not None:
                self._codes = codes
            monitor = self._codes["monitor"] or {}
            mil = monitor.get("mil")
            elapsed = round(log.elapsed, 1)
            if linked:
                sample = {"t": elapsed, "rpm": values.get("rpm"), "coolant": values.get("coolant")}
                if len(self._samples) < MAX_WARMUP_SAMPLES:
                    self._samples.append(sample)
                self._history.append(sample)
                reading = dict(
                    values,
                    mil=mil,
                    stored=self._codes["stored"],
                    pending=self._codes["pending"],
                    readiness=monitor.get("readiness", []),
                )
                findings = assess(reading) + warmup_findings(self._samples)
                log.write(values)
            else:
                findings = [Finding(
                    "no-link", "info", "No vehicle link",
                    "The adapter cannot reach the car. Turn the ignition on (the engine can stay off) "
                    "and check the adapter.",
                )]
            self._apply_codes_locked()
            self._state.update(
                link=link,
                live=_live_block(values),
                findings=[f.to_dict() for f in findings],
                health=health(findings) if linked else "waiting",
                elapsed_s=elapsed,
                updated=datetime.now().isoformat(timespec="seconds"),
                error=None,
            )
