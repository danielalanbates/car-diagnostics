"""Command-line interface: ports, scan, serve and summary."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

from cardiag import __version__
from cardiag.analysis import assess, health, warmup_findings
from cardiag.connection import Vehicle, VehicleError
from cardiag.logbook import read_session, summarize
from cardiag.ports import list_ports
from cardiag.simulator import ELM327Simulator, SimVehicle
from cardiag.vin import decode_vin

DEFAULT_PORT = 8765
SIM_BAUD = 38400


def default_data_dir() -> Path:
    override = os.environ.get("CARDIAG_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Car Diagnostics"
    return Path.home() / ".local" / "share" / "cardiag"


def _print_scan(vehicle: Vehicle, simulated: bool) -> None:
    raw_vin = vehicle.vin()
    info = decode_vin(raw_vin) if raw_vin else None
    stored = vehicle.stored_codes()
    pending = vehicle.pending_codes()
    monitor = vehicle.monitor()
    values = vehicle.live()
    findings = assess({
        **values,
        "mil": monitor.get("mil"),
        "stored": stored,
        "pending": pending,
        "readiness": monitor.get("readiness", []),
    })

    print(f"Car Diagnostics scan{' (simulated adapter)' if simulated else ''}")
    print(f"  Adapter   {vehicle.adapter_version() or 'unknown'}")
    print(f"  Protocol  {vehicle.protocol_name() or 'unknown'}")
    if info is not None:
        check = "check digit OK" if info.check_digit_ok else "check digit does not match"
        print(f"  VIN       {info.vin} ({check}; model year {info.model_year or 'unknown'}; "
              f"{info.manufacturer or 'manufacturer not in built-in list'})")
    print(f"  Lamp      {'on' if monitor.get('mil') else 'off'}, {monitor.get('dtc_count', 0)} stored")

    print("\nStored codes")
    if not stored:
        print("  none")
    for code, text in stored:
        print(f"  {code}  {text or 'no description'}")
    if pending:
        print("\nPending codes")
        for code, text in pending:
            print(f"  {code}  {text or 'no description'}")

    print("\nLive values")
    for sensor in ("rpm", "speed", "coolant", "intake", "load", "throttle", "maf",
                   "stft1", "ltft1", "stft2", "ltft2", "voltage", "fuel"):
        raw = values.get(sensor)
        shown = "n/a" if raw is None else f"{raw:.{_decimals(sensor)}f}"
        print(f"  {sensor:<9} {shown}")

    print("\nFindings")
    for finding in findings:
        print(f"  [{finding.severity}] {finding.title}: {finding.detail}")
    print(f"\nHealth: {health(findings)}")


def _decimals(key: str) -> int:
    from cardiag.sensors import SENSOR_BY_KEY

    return SENSOR_BY_KEY[key].decimals


def _cmd_ports(_args: Any) -> int:
    ports = list_ports()
    if not ports:
        print("No serial devices found. Plug in the adapter, or use the built-in simulator: "
              "`cardiag scan --simulate`.")
        return 0
    for port in ports:
        print(f"{port['path']}  {port['label']}")
    return 0


def _cmd_scan(args: Any) -> int:
    simulator: Optional[ELM327Simulator] = None
    vehicle: Optional[Vehicle] = None
    try:
        if args.simulate:
            simulator = ELM327Simulator(SimVehicle())
            simulator.start()
            path, baud = simulator.path, SIM_BAUD
        elif args.port:
            path, baud = args.port, None
        else:
            print("Give --port PATH or --simulate. See `cardiag ports`.", file=sys.stderr)
            return 2
        vehicle = Vehicle(path, baud)
        vehicle.connect()
        _print_scan(vehicle, simulated=args.simulate)
        return 0
    except VehicleError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        if vehicle is not None:
            vehicle.close()
        if simulator is not None:
            simulator.stop()


def _cmd_serve(args: Any) -> int:
    from cardiag.server import create_server
    from cardiag.service import Service

    service = Service(args.data_dir)
    try:
        server = create_server(service, port=args.port)
    except OSError:
        print(f"Port {args.port} is already in use. If Car Diagnostics is running, open "
              f"http://127.0.0.1:{args.port}/ instead.", file=sys.stderr)
        return 1
    service.start()
    print(f"Car Diagnostics {__version__} is running at http://127.0.0.1:{args.port}/ (Control-C to stop).")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        service.shutdown()
    return 0


def _cmd_summary(args: Any) -> int:
    rows = read_session(args.file)
    if not rows:
        print("The file has no readings.", file=sys.stderr)
        return 1
    duration = rows[-1].get("elapsed_s") or 0.0
    print(f"{len(rows)} readings over {duration / 60:.1f} min\n")
    print(f"{'column':<10}{'min':>10}{'avg':>10}{'max':>10}")
    for key, stats in summarize(rows).items():
        if key == "elapsed_s":
            continue
        print(f"{key:<10}{stats['min']:>10.2f}{stats['avg']:>10.2f}{stats['max']:>10.2f}")
    samples = [{"t": r.get("elapsed_s") or 0.0, "rpm": r.get("rpm"), "coolant": r.get("coolant")} for r in rows]
    for finding in warmup_findings(samples):
        print(f"\n{finding.title}. {finding.detail}")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="cardiag", description="Read and analyse an ELM327-compatible OBD-II adapter.")
    parser.add_argument("--version", action="version", version=f"cardiag {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("ports", help="list serial devices that could be an adapter").set_defaults(func=_cmd_ports)

    scan = sub.add_parser("scan", help="read codes, readiness and live values once")
    scan.add_argument("--port", help="serial device path, as listed by `cardiag ports`")
    scan.add_argument("--simulate", action="store_true", help="use the built-in simulated adapter")
    scan.set_defaults(func=_cmd_scan)

    serve = sub.add_parser("serve", help="start the local web interface on 127.0.0.1")
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    serve.add_argument("--data-dir", type=Path, default=default_data_dir())
    serve.set_defaults(func=_cmd_serve)

    summary = sub.add_parser("summary", help="summarise a saved session CSV")
    summary.add_argument("file", type=Path)
    summary.set_defaults(func=_cmd_summary)

    args = parser.parse_args(argv)
    return int(args.func(args))
