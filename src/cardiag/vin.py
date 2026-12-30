"""Offline VIN decoding: format, check digit, model year, region and a short WMI list."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Optional

_VIN_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")
_TRANSLIT = {
    **{str(d): d for d in range(10)},
    "A": 1, "B": 2, "C": 3, "D": 4, "E": 5, "F": 6, "G": 7, "H": 8,
    "J": 1, "K": 2, "L": 3, "M": 4, "N": 5, "P": 7, "R": 9,
    "S": 2, "T": 3, "U": 4, "V": 5, "W": 6, "X": 7, "Y": 8, "Z": 9,
}
_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)
# Model-year codes for 1980-2000. I, O, Q, U, Z and 0 are never used.
_YEAR_LETTERS = "ABCDEFGHJKLMNPRSTVWXY"

# Hand-entered sample of common World Manufacturer Identifiers (first three characters).
# Not exhaustive. Unknown codes are reported as unknown, never guessed.
_WMI = {
    "1FA": "Ford (passenger)", "1FT": "Ford (truck)", "1FM": "Ford (multipurpose)",
    "3FA": "Ford (Mexico)", "1G1": "Chevrolet (passenger)", "1GC": "Chevrolet (truck)",
    "2G1": "Chevrolet (Canada)", "1G6": "Cadillac", "1HG": "Honda (US)", "2HG": "Honda (Canada)",
    "5FN": "Honda (SUV, US)", "JHM": "Honda (Japan)", "1J4": "Jeep", "1C4": "Chrysler / Jeep",
    "1N4": "Nissan (US)", "JN1": "Nissan (Japan)", "4T1": "Toyota (US)", "2T1": "Toyota (Canada)",
    "5TD": "Toyota (SUV, US)", "JTD": "Toyota (Japan)", "JTM": "Toyota (SUV, Japan)",
    "4S3": "Subaru (US)", "JF1": "Subaru (Japan)", "JM1": "Mazda (Japan)", "JMZ": "Mazda (Japan)",
    "KMH": "Hyundai", "5NP": "Hyundai (US)", "KM8": "Hyundai (SUV)", "KNA": "Kia",
    "5YJ": "Tesla", "WBA": "BMW", "WBS": "BMW M", "WDD": "Mercedes-Benz",
    "WDC": "Mercedes-Benz (SUV)", "WVW": "Volkswagen", "3VW": "Volkswagen (Mexico)",
    "WAU": "Audi", "WP0": "Porsche", "YV1": "Volvo", "SAL": "Land Rover", "SAJ": "Jaguar",
    "ZFA": "Fiat", "VF1": "Renault", "TMB": "Skoda", "VSS": "SEAT", "ZAM": "Maserati",
    "ZFF": "Ferrari", "ZHW": "Lamborghini",
}


@dataclass
class VinInfo:
    vin: str
    format_ok: bool
    check_digit_ok: Optional[bool]
    model_year: Optional[int]
    region: Optional[str]
    wmi: str
    manufacturer: Optional[str]
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def check_digit(vin: str) -> str:
    """Expected check digit (9th character) for a 17-character VIN."""
    total = sum(_TRANSLIT[c] * w for c, w in zip(vin, _WEIGHTS))
    remainder = total % 11
    return "X" if remainder == 10 else str(remainder)


def model_year_candidates(code: str) -> list[int]:
    """Years that share a model-year code (the code repeats every 30 years)."""
    if code in _YEAR_LETTERS:
        base = 1980 + _YEAR_LETTERS.index(code)
        return [base, base + 30]
    if code in "123456789":
        base = 2000 + int(code)
        return [base, base + 30]
    return []


def pick_model_year(code: str, today: Optional[date] = None) -> Optional[int]:
    """Most recent candidate year that is not more than one year in the future."""
    limit = (today or date.today()).year + 1
    candidates = [y for y in model_year_candidates(code) if y <= limit]
    return max(candidates) if candidates else None


def region_for(first_char: str) -> Optional[str]:
    """Broad region from the first VIN character (SAE J272 / ISO 3779 ranges)."""
    if first_char in "ABCDEFGH":
        return "Africa"
    if first_char in "JKLMNPR":
        return "Asia"
    if first_char in "STUVWXYZ":
        return "Europe"
    if first_char in "12345":
        return "North America"
    if first_char in "67":
        return "Oceania"
    if first_char in "89":
        return "South America"
    return None


def decode_vin(raw: str, today: Optional[date] = None) -> VinInfo:
    vin = (raw or "").strip().upper()
    wmi = vin[:3]
    if not _VIN_RE.match(vin):
        return VinInfo(
            vin=vin,
            format_ok=False,
            check_digit_ok=None,
            model_year=None,
            region=region_for(vin[:1]) if vin else None,
            wmi=wmi,
            manufacturer=_WMI.get(wmi),
            notes=["A VIN is 17 characters and never contains I, O or Q."],
        )
    notes: list[str] = []
    check_ok = check_digit(vin) == vin[8]
    if not check_ok:
        notes.append("The check digit (9th character) does not match. The VIN may be misread or invented.")
    manufacturer = _WMI.get(wmi)
    if manufacturer is None:
        notes.append(f"World manufacturer code {wmi} is not in the built-in list.")
    return VinInfo(
        vin=vin,
        format_ok=True,
        check_digit_ok=check_ok,
        model_year=pick_model_year(vin[9], today),
        region=region_for(vin[0]),
        wmi=wmi,
        manufacturer=manufacturer,
        notes=notes,
    )
