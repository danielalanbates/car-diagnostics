"""Session logs: one CSV per connection, kept in the local data folder (never in git)."""

from __future__ import annotations

import csv
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from cardiag.sensors import SENSORS

COLUMNS = ("elapsed_s", *[sensor.key for sensor in SENSORS])


class SessionLog:
    def __init__(self, directory: Path, started: Optional[datetime] = None):
        directory.mkdir(parents=True, exist_ok=True)
        stamp = (started or datetime.now()).strftime("%Y%m%d-%H%M%S")
        self.path = directory / f"session-{stamp}.csv"
        self._handle = self.path.open("w", newline="", encoding="utf-8")
        self._writer = csv.DictWriter(self._handle, fieldnames=COLUMNS)
        self._writer.writeheader()
        self._t0 = time.monotonic()

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self._t0

    def write(self, values: dict[str, Any]) -> None:
        row = {key: values.get(key) for key in COLUMNS}
        row["elapsed_s"] = round(self.elapsed, 1)
        self._writer.writerow(row)
        self._handle.flush()

    def close(self) -> None:
        if not self._handle.closed:
            self._handle.close()


def read_session(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(newline="", encoding="utf-8") as handle:
        for raw in csv.DictReader(handle):
            row: dict[str, Any] = {}
            for key, text in raw.items():
                try:
                    row[key] = float(text) if text else None
                except ValueError:
                    row[key] = None
            rows.append(row)
    return rows


def summarize(rows: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Minimum, average and maximum for each numeric column that has data."""
    summary: dict[str, dict[str, float]] = {}
    for key in COLUMNS:
        values = [row[key] for row in rows if row.get(key) is not None]
        if values:
            summary[key] = {
                "min": min(values),
                "avg": sum(values) / len(values),
                "max": max(values),
                "n": float(len(values)),
            }
    return summary
