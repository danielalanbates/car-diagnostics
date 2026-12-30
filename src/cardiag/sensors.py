"""Live sensors the app reads, mapped to python-OBD command names."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Sensor:
    key: str
    label: str
    command: str  # python-OBD command name, e.g. "RPM" (Mode 01 PID 0C)
    unit: str
    decimals: int = 0


SENSORS: tuple[Sensor, ...] = (
    Sensor("rpm", "Engine speed", "RPM", "rpm"),
    Sensor("speed", "Vehicle speed", "SPEED", "km/h"),
    Sensor("coolant", "Coolant temperature", "COOLANT_TEMP", "\u00b0C"),
    Sensor("intake", "Intake air temperature", "INTAKE_TEMP", "\u00b0C"),
    Sensor("load", "Engine load", "ENGINE_LOAD", "%", 1),
    Sensor("throttle", "Throttle position", "THROTTLE_POS", "%", 1),
    Sensor("maf", "Mass air flow", "MAF", "g/s", 2),
    Sensor("stft1", "Short-term fuel trim, bank 1", "SHORT_FUEL_TRIM_1", "%", 1),
    Sensor("ltft1", "Long-term fuel trim, bank 1", "LONG_FUEL_TRIM_1", "%", 1),
    Sensor("stft2", "Short-term fuel trim, bank 2", "SHORT_FUEL_TRIM_2", "%", 1),
    Sensor("ltft2", "Long-term fuel trim, bank 2", "LONG_FUEL_TRIM_2", "%", 1),
    Sensor("voltage", "Control module voltage", "CONTROL_MODULE_VOLTAGE", "V", 2),
    Sensor("fuel", "Fuel level", "FUEL_LEVEL", "%", 1),
    Sensor("runtime", "Engine run time", "RUN_TIME", "s"),
)

SENSOR_BY_KEY: dict[str, Sensor] = {s.key: s for s in SENSORS}
