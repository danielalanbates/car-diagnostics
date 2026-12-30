"""Plain-language checks on one reading, and on a warm-up session.

The thresholds are rules of thumb for a warm, running engine. Findings flag
things worth a look. They are not a diagnosis.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable

SEVERITY_RANK = {"ok": 0, "info": 1, "warn": 2, "alert": 3}
RUNNING_RPM = 300


@dataclass(frozen=True)
class Finding:
    id: str
    severity: str
    title: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def code_severity(code: str, mil_on: bool) -> str:
    """Severity for one stored code. Codes without a specific rule follow the lamp."""
    if "P0300" <= code <= "P0312":
        return "alert"  # misfires can overheat and damage the catalytic converter
    if code == "P0A80":
        return "alert"  # hybrid battery pack
    if code in ("P0171", "P0172", "P0174", "P0175", "P0420", "P0430"):
        return "warn"  # fuel trim limits and catalyst efficiency
    if "P0130" <= code <= "P0167":
        return "warn"  # oxygen sensor circuits and heaters
    if "P0440" <= code <= "P0459":
        return "info"  # evaporative emissions, often a loose fuel cap
    if code.startswith("U"):
        return "warn"  # network communication
    return "warn" if mil_on else "info"


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def assess(reading: dict[str, Any]) -> list[Finding]:
    """Rules applied to one reading.

    Keys (all optional): rpm, speed, coolant, voltage, stft1, ltft1, stft2, ltft2,
    mil (bool), stored and pending (lists of (code, text)),
    readiness (list of dicts with name, available, complete).
    """
    findings: list[Finding] = []
    mil = bool(reading.get("mil"))
    stored = list(reading.get("stored") or [])
    pending = list(reading.get("pending") or [])
    rpm = reading.get("rpm")
    speed = reading.get("speed")
    running = rpm is not None and rpm >= RUNNING_RPM
    at_idle = running and speed == 0

    if stored:
        worst = max((code_severity(code, mil) for code, _ in stored), key=SEVERITY_RANK.__getitem__)
        findings.append(Finding(
            "codes-stored",
            worst,
            f"{_plural(len(stored), 'stored trouble code')}",
            "; ".join(f"{code} {text or 'no description'}" for code, text in stored),
        ))
    if pending:
        findings.append(Finding(
            "codes-pending",
            "info",
            _plural(len(pending), "pending code"),
            "Pending codes are faults seen once and not yet confirmed. Watch whether they "
            "become stored codes: " + "; ".join(code for code, _ in pending) + ".",
        ))
    if mil and not stored:
        findings.append(Finding(
            "mil-without-codes",
            "warn",
            "Check engine light is on, but no stored code was read",
            "Read again after a short drive, check for pending codes, or have the freeze-frame "
            "data reviewed.",
        ))

    volts = reading.get("voltage")
    if running and volts is not None:
        if volts < 12.0:
            findings.append(Finding(
                "charging", "alert", "Battery is not being charged",
                f"The control module reads {volts:.2f} V with the engine running. Check the "
                "alternator output, the drive belt and the battery terminals.",
            ))
        elif volts < 13.2:
            findings.append(Finding(
                "charging", "warn", "Charging voltage is low",
                f"{volts:.2f} V with the engine running. A healthy system usually reads about "
                "13.5 to 14.8 V.",
            ))
        elif volts > 15.0:
            findings.append(Finding(
                "charging", "alert", "Charging voltage is high",
                f"{volts:.2f} V with the engine running. Voltage above about 15 V can damage the "
                "battery and electronics. Check the charging system.",
            ))

    coolant = reading.get("coolant")
    if running and coolant is not None:
        if coolant >= 110:
            findings.append(Finding(
                "coolant", "alert", "Engine is overheating",
                f"Coolant reads {coolant:.0f} °C. Stop and let the engine cool. Never open a hot "
                "cooling system.",
            ))
        elif coolant >= 100:
            findings.append(Finding(
                "coolant", "warn", "Coolant temperature is high",
                f"Coolant reads {coolant:.0f} °C. Check the coolant level, the cooling fans and "
                "the thermostat.",
            ))

    for bank in (1, 2):
        short_term = reading.get(f"stft{bank}")
        long_term = reading.get(f"ltft{bank}")
        if not running or short_term is None or long_term is None:
            continue
        combined = short_term + long_term
        if abs(combined) < 10:
            continue
        lean = combined > 0
        findings.append(Finding(
            f"fuel-trim-b{bank}",
            "alert" if abs(combined) >= 25 else "warn",
            f"Fuel trim is {'high' if lean else 'low'} on bank {bank}: running {'lean' if lean else 'rich'}",
            f"Short and long-term trim add up to {combined:+.1f}%. Lean (positive) means the "
            "computer adds fuel to offset unmetered air or low fuel pressure: check for vacuum "
            "leaks and the MAF sensor. Rich (negative) means extra fuel: check for leaking "
            "injectors, high fuel pressure or a clogged air filter. Check at warm idle.",
        ))

    if at_idle and rpm is not None:
        if rpm > 1000:
            findings.append(Finding(
                "idle-high", "info", "Idle is above 1000 rpm",
                f"{rpm:.0f} rpm with the car stopped. Normal when cold or just after a start. "
                "Recheck when warm.",
            ))
        elif rpm < 450:
            findings.append(Finding(
                "idle-low", "warn", "Idle is very low",
                f"{rpm:.0f} rpm with the car stopped. The engine may stall. Check for vacuum "
                "leaks and the idle control.",
            ))
    open_monitors = [
        str(m["name"]).replace("_", " ").lower()
        for m in reading.get("readiness") or []
        if m.get("available") and not m.get("complete")
    ]
    if open_monitors:
        findings.append(Finding(
            "readiness", "info",
            f"{_plural(len(open_monitors), 'emissions monitor')} not complete",
            "Normal after a code clear or a battery disconnect. A full drive cycle (cold start, "
            "idle, steady cruise, deceleration) completes them. Open: " + ", ".join(open_monitors) + ".",
        ))

    if not any(SEVERITY_RANK[f.severity] >= SEVERITY_RANK["warn"] for f in findings):
        findings.append(Finding(
            "all-clear", "ok", "No problems found",
            "Nothing in this reading needs attention. Items marked info are context, not faults.",
        ))
    return findings


def health(findings: Iterable[Finding]) -> str:
    """Overall state: 'action', 'attention' or 'ok'."""
    worst = max((SEVERITY_RANK[f.severity] for f in findings), default=0)
    if worst >= SEVERITY_RANK["alert"]:
        return "action"
    if worst >= SEVERITY_RANK["warn"]:
        return "attention"
    return "ok"


def warmup_findings(samples: list[dict[str, Any]]) -> list[Finding]:
    """Warm-up check over a session. Each sample has 't' (seconds), 'rpm' and 'coolant'."""
    driven = [s for s in samples if s.get("coolant") is not None and (s.get("rpm") or 0) >= RUNNING_RPM]
    if len(driven) < 2:
        return []
    start, end = driven[0]["t"], driven[-1]["t"]
    for sample in driven:
        if sample["coolant"] >= 80:
            minutes = (sample["t"] - start) / 60
            return [Finding(
                "warmup", "info", f"Reached 80 °C after {minutes:.1f} min",
                "Warm-up time is a rough check of the thermostat and the coolant sensor. Compare it "
                "with earlier drives.",
            )]
    peak = max(s["coolant"] for s in driven)
    if end - start >= 600 and peak < 75:
        return [Finding(
            "warmup-slow", "warn", "Engine did not reach 80 °C in 10 minutes",
            f"Peak coolant was {peak:.0f} °C. A thermostat stuck open is a common cause. Also check "
            "the coolant temperature sensor.",
        )]
    return []
