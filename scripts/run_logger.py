#!/usr/bin/env python3
"""Smoke-test / demo entry point: connects to iRacing, logs telemetry into a
rolling per-lap buffer, and prints the car setup whenever it changes.

Settings (polling frequency, log directory, etc.) come from config.ini in
the project root - see iracing_copilot/config.py for the full list and
defaults. Console output is also written to a syslog-style session log
file, and every telemetry sample is appended to a separate newline-
delimited JSON log - both under config.ini's [logging] log_dir.

Usage:
    python scripts/run_logger.py              # connect to a live, running iRacing session
    python scripts/run_logger.py --test FILE  # replay a dumped shared-memory snapshot

To create a snapshot for --test while iRacing is running:
    python -m irsdk --dump snapshot.bin
"""

import argparse
import os
import sys
import time

_PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "lib", "pyirsdk"))  # vendored irsdk.py - see lib/pyirsdk/VENDORED.md
sys.path.insert(0, _PROJECT_ROOT)

from iracing_copilot.car_setup import CarSetupReader
from iracing_copilot.config import load_config
from iracing_copilot.logging_setup import log_telemetry_sample, setup_logging
from iracing_copilot.session import IRacingSession
from iracing_copilot.telemetry import TelemetryLogger


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", help="replay a dumped irsdk shared-memory file instead of connecting live")
    args = parser.parse_args()

    config = load_config()
    logger, telemetry_logger, session_log_path, telemetry_log_path = setup_logging(
        config.log_dir, config.console_log_level
    )
    logger.info(f"session log: {session_log_path}")
    logger.info(f"telemetry log: {telemetry_log_path}")

    session = IRacingSession(test_file=args.test)
    telemetry = TelemetryLogger(session.ir, max_laps=config.max_laps_buffered)
    car_setup = CarSetupReader(session.ir)

    logger.info("waiting for iRacing...")
    last_lap_printed = None

    try:
        while True:
            if session.poll_connection():
                logger.info("connected" if session.is_connected else "disconnected")

            if session.is_connected:
                sample = telemetry.poll()
                if sample is not None:
                    log_telemetry_sample(telemetry_logger, sample)

                setup = car_setup.poll_for_update()
                if setup is not None:
                    logger.info(f"car setup changed (update count {setup.get('UpdateCount')}): {setup}")

                if sample is not None and sample.get("Lap") != last_lap_printed:
                    last_lap_printed = sample.get("Lap")
                    speed = sample.get("Speed")
                    speed_str = f"{speed:.1f} m/s" if speed is not None else "n/a"
                    logger.info(f"on lap {last_lap_printed}, speed={speed_str}")

            time.sleep(1 / config.poll_hz)
    except KeyboardInterrupt:
        pass
    finally:
        session.shutdown()


if __name__ == "__main__":
    main()
