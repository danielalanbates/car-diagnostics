# Car Diagnostics

Read trouble codes, live engine data and emissions-monitor status from a car's OBD-II port, using an ELM327-compatible adapter. The app runs on your computer and serves its page on 127.0.0.1 only.

**Status: 0.1.0 preview.** Tested with the built-in simulated adapter. It has not yet been tested with a real car. Please report problems.

## What it does

- Connects to ELM327 v1.5-compatible adapters over USB, or over Bluetooth on macOS (shown as a `/dev/cu.*` device).
- Reads stored and pending trouble codes with their descriptions, and clears them on request.
- Shows the check-engine lamp and emissions-monitor readiness.
- Reads live values: engine speed, coolant and intake temperature, engine load, throttle, airflow, fuel trims, control-module voltage, fuel level and run time.
- Decodes the VIN: check digit, model year, region, and manufacturer where the built-in list knows it.
- Explains findings in plain language, with a severity for each.
- Saves each connected session to a CSV file on your computer.

## Requirements

- Python 3.10 or newer
- An ELM327 v1.5-compatible adapter, genuine or clone
- macOS or Linux

## Install

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
```

## Use

| Command | What it does |
|---|---|
| `cardiag ports` | Lists serial devices that could be an adapter |
| `cardiag scan --port PORT` | Reads codes, readiness and live values once, and prints a report |
| `cardiag scan --simulate` | The same report, from the built-in simulated adapter |
| `cardiag serve` | Starts the web page at http://127.0.0.1:8765/ (stop with Control-C) |
| `cardiag summary FILE.csv` | Summarises a saved session |

Turn the ignition on (the engine can stay off) and plug in the adapter. In the web page, pick the adapter and press Connect.

## Safety

- Read the codes before you clear them. Clearing erases stored codes and freeze-frame data and resets the emissions monitors. The car may fail an emissions test until the monitors complete again, which usually takes several days of normal driving.
- Do not use the page while driving.
- Findings are rules of thumb, not a diagnosis. Most faults need a workshop check.
- Never open a hot cooling system.

## Privacy

- The app makes no network requests.
- Readings stay on your computer. Session files hold sensor values only, not the VIN.
- The page accepts requests from this computer only, and it checks the Host and Origin headers of each request.

Session files are saved in:

- macOS: `~/Library/Application Support/Car Diagnostics/sessions/`
- Linux: `~/.local/share/cardiag/sessions/`

Set `CARDIAG_DATA_DIR` to change the location.

## Limits

- Reads the standard OBD-II modes 01, 03, 04, 07 and 09 (VIN). Manufacturer-specific codes and bidirectional tests are not supported.
- Adapters vary. Cheap clones can miss replies or time out. Retry the connection if a read fails.
- The built-in manufacturer list is short, so most VINs show only the region and model year.

## Development

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
```

The simulated adapter (`src/cardiag/simulator.py`) answers over a pseudo-terminal, so the tests run python-OBD's real connection code.

## Licence

Copyright (c) 2026 Daniel Bates / Bates LLC. All rights reserved.

Licensed under the PolyForm Noncommercial License 1.0.0 (see LICENSE). Noncommercial use is free. Commercial use needs a separate licence. The standard terms are a royalty of ten percent (10%) of the gross revenue attributable to the product or service that includes this software. Third-party components are listed in NOTICE.

Contact: help@batesai.org · https://batesai.org
